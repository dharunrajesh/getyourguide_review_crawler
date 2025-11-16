import argparse
import concurrent.futures
import json
import os
import threading
import pandas as pd
import requests
import urllib3
import re
import time

# Disable SSL warnings for proxies
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

class GetYourGuide:
    def __init__(self, url: str, sort: str, output_file_path: str, proxies: dict):
        self.url = url
        self.sort = sort
        self.output_file_path = output_file_path
        self.proxies = proxies
        self.lock = threading.Lock()
        self.header_written = False

    def execute(self):
        activity_id = self.get_activity_id()
        print(f"Activity ID: {activity_id}")
        self.get_reviews(activity_id)

    def get_activity_id(self):
        print(f"Checking URL: {self.url}")
        match = re.search(r'-t(\d+)/', self.url)
        if match:
            return match.group(1)
        else:
            raise ValueError("Invalid URL format or activity ID not found")

    def get_reviews(self, activity_id):
        offset = 0
        final_data = []

        # Initial request to get total review count and average rating
        base_url = f"https://travelers-api.getyourguide.com/activities/{activity_id}/reviews?limit=1&offset=0&sort={self.sort}"
        try:
            response = requests.get(base_url, headers=self.headers(), proxies=self.proxies, verify=False, timeout=10)
        except requests.RequestException as e:
            print(f"Initial request failed: {e}")
            return

        print(f"Initial Status: {response.status_code}")
        if response.status_code == 400:
            print("Status 400 - stopping current URL and moving to next.")
            return
        if response.status_code != 200:
            print(f"Error: {response.status_code}, {response.text}")
            return

        try:
            json_output = response.json()
        except ValueError:
            print("Failed to parse JSON from initial response.")
            return

        if 'totalCount' not in json_output:
            print("ERROR: 'totalCount' not found in response.")
            return

        total_reviews = json_output['totalCount']
        average_rating = json_output.get('averageRating', '')
        print(f"Total Reviews Found: {total_reviews}")

        # Fetch reviews in batches
        while offset < total_reviews:
            url = f"https://travelers-api.getyourguide.com/activities/{activity_id}/reviews?limit=50&offset={offset}&sort={self.sort}"

            for attempt in range(3):  # Retry up to 3 times
                print(f"Fetching offset {offset}, attempt {attempt + 1}...")
                try:
                    response = requests.get(url, headers=self.headers(), proxies=self.proxies, verify=False, timeout=10)
                except requests.RequestException as e:
                    print(f"Request failed: {e}, retrying...")
                    time.sleep(2 ** attempt)  # Exponential backoff
                    continue

                print(f"Status: {response.status_code}")
                if response.status_code == 400:
                    print("Status 400 - stopping current URL")
                    return  # Stop processing this URL entirely

                if response.status_code != 200:
                    print(f"Non-200 status: {response.status_code}, retrying...")
                    time.sleep(2 ** attempt)
                    continue

                try:
                    reviews = response.json().get('reviews', [])
                except ValueError:
                    print("Invalid JSON response, retrying...")
                    time.sleep(2 ** attempt)
                    continue

                if not reviews:
                    print("No reviews found, stopping all further requests.")
                    return  # Stops the entire get_reviews() function

                # Process reviews
                for review in reviews:
                    final_data.append({
                        "Author": review.get('author', {}).get('fullName', ''),
                        "Location": review.get('author', {}).get('country', ''),
                        "Review": review.get('message', ''),
                        "Review_Rating": review.get('rating', ''),
                        "Date": review.get('created', ''),
                        "Average_Rating": average_rating,
                        "Sort": self.sort,
                        "URL": self.url
                    })

                # Write data and move to next offset
                self.write_csv(final_data)
                final_data.clear()
                offset += 50
                break  # Exit retry loop if successful

            else:
                print(f"Failed to fetch reviews at offset {offset} after 3 attempts. Skipping...")
                offset += 50

    def headers(self):
        return {
            'Accept': 'application/json, text/plain, */*',
            'Connection': 'keep-alive',
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36',
            'accept-language': 'en-US',
        }

    def write_csv(self, data):
        if not data:
            return
        df = pd.DataFrame(data)
        with self.lock:
            df.to_csv(self.output_file_path, mode='a', header=not self.header_written, index=False)
            if not self.header_written:
                self.header_written = True
        print("written to csv")  # Print after writing each batch

def read_csv(input_file_path):
    df = pd.read_csv(input_file_path)
    if 'sort' not in df.columns:
        df['sort'] = 'recommended'
    return list(zip(df['url'], df['sort']))

def load_proxies(proxy_file):
    with open(proxy_file, 'r') as f:
        proxy_line = f.read().strip()
    return {
        'http': f"http://{proxy_line}",
        'https': f"http://{proxy_line}"
    }

def scrape_reviews(url, sort, output_file_path, proxies):
    print(f"Processing: {url} | Sort: {sort}")
    GetYourGuide(url, sort, output_file_path, proxies).execute()

def main(input_file_path: str, output_file_path: str, proxy_file: str):
    proxies = load_proxies(proxy_file)
    url_sort_list = read_csv(input_file_path)
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(scrape_reviews, url, sort, output_file_path, proxies) for url, sort in url_sort_list]
        concurrent.futures.wait(futures)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument('--input_file_path', type=str, required=True, help="Input CSV with 'url' and optional 'sort' column")
    parser.add_argument('--output_file_path', type=str, required=True, help="Output CSV file")
    parser.add_argument('--proxy_file', type=str, required=True, help="Proxy file path (single proxy string)")
    args = parser.parse_args()

    main(args.input_file_path, args.output_file_path, args.proxy_file)


# python getyourguide_review_crawler.py --input_file_path="getyourguide_input.csv" --output_file_path="getyourguide_output.csv" --proxy_file="C:\\Users\\Admin\\Documents\\proxy\\deliveryteam_webunlocker.txt"
