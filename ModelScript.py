import re
import csv
import sys
import json
import time
import hashlib
from collections import defaultdict
from urllib.parse import urljoin

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from bs4 import BeautifulSoup


# ------------------------------------------------------------------ #
#  Browser setup                                                       #
# ------------------------------------------------------------------ #

def build_driver():
    options = Options()
    options.add_argument("--headless")              # use legacy flag for older ChromeDriver
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1920,1080")
    options.add_argument(
        "user-agent=Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
    options.add_argument("--ignore-certificate-errors")
    options.page_load_strategy = 'normal'           # explicit — prevents capability parse error

    # ChromeDriver must be on your PATH, or pass:
    # Service(executable_path="/path/to/chromedriver")
    driver = webdriver.Chrome(service=Service(), options=options)
    driver.set_page_load_timeout(30)
    return driver


# ------------------------------------------------------------------ #
#  Main extractor                                                      #
# ------------------------------------------------------------------ #

class Fixed3DExtractor:
    def __init__(self, base_url, delay=2.0, source_label=None):
        self.base_url     = base_url
        self.delay        = delay
        self.source_label = source_label or base_url

        self.model_extensions = {
            '.obj', '.fbx', '.gltf', '.glb', '.stl', '.3ds',
            '.dae', '.blend', '.3mf', '.ply', '.step', '.stp'
        }

        self.unique_files  = {}                 # md5(url) -> metadata
        self.visited_urls  = set()
        self.url_counts    = defaultdict(int)   # source_page -> count
        self.format_counts = defaultdict(int)   # ext -> count
        self.date_counts   = defaultdict(int)   # date -> count

        print("Launching headless Chrome...")
        self.driver = build_driver()

    # ---------------------------------------------------------------- #
    #  Page loading — waits for JS to finish rendering                  #
    # ---------------------------------------------------------------- #

    def load_page(self, url):
        """
        Navigate to URL with a real Chrome instance so JavaScript runs.
        Waits for <body>, then scrolls to trigger lazy-load, then returns
        a BeautifulSoup of the fully-rendered page source.
        """
        try:
            self.driver.get(url)
            WebDriverWait(self.driver, 15).until(
                EC.presence_of_element_located((By.TAG_NAME, "body"))
            )
            # Let async/deferred JS settle
            time.sleep(self.delay)
            # Scroll to bottom to fire any infinite-scroll / lazy-load listeners
            self.driver.execute_script(
                "window.scrollTo(0, document.body.scrollHeight);"
            )
            time.sleep(1)
            return BeautifulSoup(self.driver.page_source, 'html.parser')
        except Exception as e:
            print(f"  x Failed to load {url[:80]}: {e}")
            return None

    # ---------------------------------------------------------------- #
    #  Model URL extraction                                             #
    # ---------------------------------------------------------------- #

    def extract_model_urls(self, soup, page_url):
        model_urls = set()

        # 1. Direct <a href> links ending in a 3D extension
        for link in soup.find_all('a', href=True):
            full_url = urljoin(page_url, link['href'])
            if any(full_url.lower().endswith(ext) for ext in self.model_extensions):
                model_urls.add(full_url)

        # 2. Any link whose text says "download"
        for link in soup.find_all('a', href=True):
            if 'download' in link.get_text().lower():
                model_urls.add(urljoin(page_url, link['href']))

        # 3. data-* attributes — JS frameworks store asset URLs here
        #    e.g. data-src, data-url, data-model, data-file, data-download
        for tag in soup.find_all(True):
            for attr, val in tag.attrs.items():
                if attr.startswith('data-') and isinstance(val, str):
                    if any(val.lower().endswith(ext) for ext in self.model_extensions):
                        model_urls.add(urljoin(page_url, val))

        # 4. Inline <script> blocks — hunt for quoted asset URLs baked into JS
        #    Catches patterns like:  "modelUrl": "https://...model.glb"
        ext_pattern = '|'.join(e.strip('.') for e in self.model_extensions)
        script_url_re = re.compile(
            r'["\']((https?://[^"\']+\.(?:' + ext_pattern + r')))["\']',
            re.IGNORECASE
        )
        for script in soup.find_all('script'):
            if script.string:
                for match in script_url_re.finditer(script.string):
                    model_urls.add(match.group(1))

        return model_urls

    # ---------------------------------------------------------------- #
    #  Metadata extraction                                              #
    # ---------------------------------------------------------------- #

    def extract_metadata(self, soup, page_url, model_url):
        metadata = {
            'title':        '',
            'description':  '',
            'upload_date':  '',
            'format':       '',
            'source_page':  page_url,
            'model_url':    model_url,
            'author':       '',
            'source_label': self.source_label,
        }

        for ext in self.model_extensions:
            if model_url.lower().endswith(ext):
                metadata['format'] = ext.strip('.')
                break

        for source in [
            soup.find('h1'),
            soup.find('title'),
            soup.find('meta', {'property': 'og:title'}),
            soup.find('meta', {'name': 'title'}),
        ]:
            if source:
                t = source.get_text().strip() if hasattr(source, 'get_text') else source.get('content', '')
                if t:
                    metadata['title'] = t
                    break

        for source in [
            soup.find('meta', {'name': 'description'}),
            soup.find('meta', {'property': 'og:description'}),
        ]:
            if source:
                d = source.get('content', '')[:200]
                if d:
                    metadata['description'] = d
                    break

        for source in [
            soup.find('meta', {'name': 'author'}),
            soup.find('a', {'class': re.compile(r'author|uploader|user', re.I)}),
            soup.find(attrs={'itemprop': 'author'}),
        ]:
            if source:
                a = source.get('content') or source.get_text('').strip()
                if a:
                    metadata['author'] = a[:80]
                    break

        page_text = soup.get_text()
        for pattern in [
            r'(\d{4}-\d{2}-\d{2})',
            r'(\d{2}/\d{2}/\d{4})',
            r'(?:Uploaded|Published|Date):\s*([^<\n]+)',
        ]:
            matches = re.findall(pattern, page_text, re.IGNORECASE)
            if matches:
                metadata['upload_date'] = matches[0].strip()
                break

        return metadata

    # ---------------------------------------------------------------- #
    #  Page crawling                                                     #
    # ---------------------------------------------------------------- #

    def process_page(self, url, depth=0, max_depth=2):
        if depth > max_depth or url in self.visited_urls:
            return 0

        indent = '  ' * depth
        print(f"{indent}[Depth {depth}] Loading: {url[:80]}")
        self.visited_urls.add(url)
        new_models = 0

        soup = self.load_page(url)
        if soup is None:
            return 0

        model_urls = self.extract_model_urls(soup, url)

        for model_url in model_urls:
            file_hash = hashlib.md5(model_url.encode()).hexdigest()
            if file_hash not in self.unique_files:
                metadata = self.extract_metadata(soup, url, model_url)
                metadata['discovered_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
                self.unique_files[file_hash] = metadata
                new_models += 1

                self.url_counts[url] += 1
                self.format_counts[metadata['format']] += 1
                if metadata['upload_date']:
                    self.date_counts[metadata['upload_date']] += 1

                label = metadata['title'][:40] or 'Untitled'
                print(f"{indent}  + Found: {label} ({metadata['format']})")

        # Follow pagination links
        if depth < max_depth and len(self.unique_files) < 100:
            next_links = list(soup.select('a.next, a[rel="next"]'))
            for link in soup.find_all('a', href=True):
                if link.get_text().strip().lower() in ('next', 'next page', '>', '>>'):
                    next_links.append(link)

            seen = set()
            for link in next_links[:3]:
                next_url = urljoin(url, link.get('href', ''))
                if next_url and next_url not in self.visited_urls and next_url not in seen:
                    seen.add(next_url)
                    new_models += self.process_page(next_url, depth + 1, max_depth)

        return new_models

    # ---------------------------------------------------------------- #
    #  Output                                                           #
    # ---------------------------------------------------------------- #

    def save_to_csv(self, filename='3d_models.csv'):
        if not self.unique_files:
            print("\nNo models found to save")
            return False
        fieldnames = ['title', 'format', 'model_url', 'upload_date',
                      'description', 'source_page', 'source_label',
                      'author', 'discovered_at']
        with open(filename, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
            writer.writeheader()
            for data in self.unique_files.values():
                writer.writerow(data)
        print(f"Saved {len(self.unique_files)} models to {filename}")
        return True

    def save_to_json(self, filename='3d_models_stats.json'):
        stats = {
            'source_label':  self.source_label,
            'base_url':      self.base_url,
            'scan_time':     time.strftime('%Y-%m-%d %H:%M:%S'),
            'total_models':  len(self.unique_files),
            'pages_visited': len(self.visited_urls),
            'by_format':      dict(self.format_counts),
            'by_source_page': dict(self.url_counts),
            'by_date':        dict(self.date_counts),
            'models':         list(self.unique_files.values()),
        }
        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(stats, f, indent=2)
        print(f"Saved stats to {filename}")
        return stats

    def print_summary(self, filename='3d_models.csv'):
        print("\n" + "="*60)
        print("SCAN COMPLETE - SUMMARY")
        print("="*60)
        print(f"Total unique 3D models : {len(self.unique_files)}")
        print(f"Pages visited          : {len(self.visited_urls)}")

        if not self.unique_files:
            print("\nNo models found.")
            print("Tips:")
            print("  The site may use a private API - check DevTools Network tab")
            print("  Try increasing delay so JS has more time to load")
            print("  Models may require a login to access download links")
            return

        print("\n-- By File Format --")
        for fmt, count in sorted(self.format_counts.items(), key=lambda x: x[1], reverse=True):
            print(f"  {fmt.upper():<10} {count:>4}")

        print("\n-- By Source Page (top 10) --")
        for page, count in sorted(self.url_counts.items(), key=lambda x: x[1], reverse=True)[:10]:
            print(f"  {count:>4}  {page[:65]}")

        if self.date_counts:
            print("\n-- By Publish Date (top 10) --")
            for date, count in sorted(self.date_counts.items(), key=lambda x: x[1], reverse=True)[:10]:
                print(f"  {count:>4}  {date}")

        print(f"\nFull details saved to '{filename}'")

    def quit(self):
        self.driver.quit()


# ------------------------------------------------------------------ #
#  Multi-site comparison                                               #
# ------------------------------------------------------------------ #

def compare_json_files(json_files):
    datasets = []
    for jf in json_files:
        with open(jf, encoding='utf-8') as f:
            datasets.append(json.load(f))

    all_formats = sorted({fmt for d in datasets for fmt in d['by_format']})

    print("\n" + "="*70)
    print("MULTI-SITE COMPARISON")
    print("="*70)
    labels = [d['source_label'][:18] for d in datasets]
    print(f"{'Metric':<26}" + "".join(f"{l:>18}" for l in labels))
    print("-"*70)

    def row(label, values):
        print(f"{label:<26}" + "".join(f"{str(v):>18}" for v in values))

    row("Total models",  [d['total_models']  for d in datasets])
    row("Pages visited", [d['pages_visited'] for d in datasets])

    print("\n-- Format breakdown --")
    for fmt in all_formats:
        row(f"  {fmt.upper()}", [d['by_format'].get(fmt, 0) for d in datasets])

    url_sets = [set(m['model_url'] for m in d['models']) for d in datasets]
    if len(url_sets) >= 2:
        overlap = url_sets[0]
        for s in url_sets[1:]:
            overlap &= s
        print(f"\n-- Duplicate model URLs across ALL sites: {len(overlap)} --")
        for u in list(overlap)[:10]:
            print(f"  {u[:80]}")

    print("="*70)


# ------------------------------------------------------------------ #
#  Entry point                                                         #
# ------------------------------------------------------------------ #

if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == '--compare':
        json_files = sys.argv[2:]
        if not json_files:
            print("Usage: python3 ModelScript.py --compare file1.json file2.json ...")
            sys.exit(1)
        compare_json_files(json_files)
        sys.exit(0)

    if len(sys.argv) < 2:
        print("Usage:")
        print('  Scan:    python3 ModelScript.py "url" [prefix] ["Label"]')
        print('  Compare: python3 ModelScript.py --compare a_stats.json b_stats.json')
        print()
        print("Examples:")
        print('  python3 ModelScript.py "https://free3d.com/3d-models/" free3d "Free3D"')
        print('  python3 ModelScript.py "https://nasa3d.arc.nasa.gov/models" nasa "NASA"')
        print('  python3 ModelScript.py --compare free3d_stats.json nasa_stats.json')
        sys.exit(1)

    url          = sys.argv[1]
    prefix       = sys.argv[2] if len(sys.argv) > 2 else '3d_models'
    source_label = sys.argv[3] if len(sys.argv) > 3 else url
    csv_file     = f"{prefix}.csv"
    json_file    = f"{prefix}_stats.json"

    print(f"Target : {url}")
    print(f"Label  : {source_label}")
    print("="*60)

    scraper = Fixed3DExtractor(url, delay=2.0, source_label=source_label)
    try:
        scraper.process_page(url, max_depth=2)
        scraper.print_summary(csv_file)
        scraper.save_to_csv(csv_file)
        scraper.save_to_json(json_file)
        print(f"\nTo compare later:")
        print(f"  python3 ModelScript.py --compare {json_file} <other_stats.json>")
    finally:
        scraper.quit()
