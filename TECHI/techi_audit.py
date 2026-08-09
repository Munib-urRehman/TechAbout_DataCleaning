
import csv
import os
import re
import requests
import time
import hashlib
import urllib.robotparser
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup

SITE = "https://www.techi.com"
USER_AGENT = "TechAboutAssessmentBot/1.0 (student assessment project; contact: student@example.com)"
CACHE_FOLDER = "cache"
SECONDS_BETWEEN_REQUESTS = 1
MAX_ARTICLES = 20
REQUEST_TIMEOUT = 10

last_request_time = 0

# basic helpers 
def wait_for_rate_limit():
    global last_request_time
    time_since_last = time.time() - last_request_time
    if time_since_last < SECONDS_BETWEEN_REQUESTS:
        time.sleep(SECONDS_BETWEEN_REQUESTS - time_since_last)
    last_request_time = time.time()

def cache_path_for(url):
    if not os.path.exists(CACHE_FOLDER):
        os.makedirs(CACHE_FOLDER)
    file_name = hashlib.md5(url.encode("utf-8")).hexdigest() + ".html"
    return os.path.join(CACHE_FOLDER, file_name)

def fetch(url):
    path = cache_path_for(url)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    wait_for_rate_limit()
    try:
        response = requests.get(
            url,
            headers={"User-Agent": USER_AGENT},
            timeout=REQUEST_TIMEOUT,
        )
    except requests.exceptions.RequestException as error:
        print("could not fetch", url, "-", error)
        return None
    if response.status_code != 200:
        print("skipping", url, "- got status code", response.status_code)
        return None

    with open(path, "w", encoding="utf-8") as f:
        f.write(response.text)

    return response.text

#  step 1: read robots.txt and find the sitemap 
def get_robots_rules_and_sitemaps():
    robots_url = SITE + "/robots.txt"
    rules = urllib.robotparser.RobotFileParser()
    rules.set_url(robots_url)
    rules.read()   

    sitemap_urls = rules.site_maps()
    if not sitemap_urls:
        sitemap_urls = [SITE + "/sitemap_index.xml"]  
    return rules, sitemap_urls

#  step 2: find article URLs from the sitemap 

def find_article_urls(rules, sitemap_urls, how_many):
    article_urls = []

    for sitemap_url in sitemap_urls:
        if len(article_urls) >= how_many:
            break
        xml_text = fetch(sitemap_url)
        if xml_text is None:
            continue

        locations = re.findall(r"<loc>(.*?)</loc>", xml_text)

        sub_sitemaps = [loc for loc in locations if "sitemap" in loc.lower() and loc.endswith(".xml")]
        if sub_sitemaps:
            post_sitemaps = [s for s in sub_sitemaps if "post-sitemap" in s]
            to_visit = post_sitemaps if post_sitemaps else sub_sitemaps
            for sub_url in to_visit:
                if len(article_urls) >= how_many:
                    break
                sub_xml = fetch(sub_url)
                if sub_xml is None:
                    continue
                sub_locations = re.findall(r"<loc>(.*?)</loc>", sub_xml)
                for url in sub_locations:
                    if len(article_urls) >= how_many:
                        break
                    if rules.can_fetch(USER_AGENT, url):
                        article_urls.append(url)
        else:
            
            for url in locations:
                if len(article_urls) >= how_many:
                    break
                if rules.can_fetch(USER_AGENT, url):
                    article_urls.append(url)

    return article_urls[:how_many]


#  step 3: read the date on the page

def parse_relative_date(text, now):
    text = text.strip().lower()
    if text == "today":
        return now
    if text == "yesterday":
        return now - timedelta(days=1)

    match = re.search(r"(\d+)\s+(minute|hour|day|week|month|year)s?\s+ago", text)
    if not match:
        return None

    amount = int(match.group(1))
    unit = match.group(2)

    if unit == "minute":
        return now - timedelta(minutes=amount)
    if unit == "hour":
        return now - timedelta(hours=amount)
    if unit == "day":
        return now - timedelta(days=amount)
    if unit == "week":
        return now - timedelta(weeks=amount)
    if unit == "month":
        return now - timedelta(days=amount * 30)  
    if unit == "year":
        return now - timedelta(days=amount * 365)  

    return None

def parse_absolute_date(text):
    text = text.strip()
    match = re.search(r"([A-Za-z]+ \d{1,2},\s*\d{4})", text)
    if not match:
        return None
    for date_format in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(match.group(1), date_format)
        except ValueError:
            continue
    return None


#  step 4: pull out the metadata from one article page 

def get_meta_content(soup, property_name):
    tag = soup.find("meta", attrs={"property": property_name})
    if tag and tag.get("content"):
        return tag["content"]
    return None

def get_article_info(url, html):
    soup = BeautifulSoup(html, "html.parser")

    slug = urlparse(url).path.strip("/").split("/")[-1]

    title = get_meta_content(soup, "og:title")
    if not title and soup.title:
        title = soup.title.get_text().strip()

    category = None
    category_link = soup.find("a", href=re.compile(r"/category/"))
    if category_link:
        category = category_link.get_text().strip()

    author_handle = None
    author_meta = get_meta_content(soup, "article:author")
    if author_meta:
        match = re.search(r"/@([a-zA-Z0-9\-_]+)/?", author_meta)
        if match:
            author_handle = "@" + match.group(1)
    if not author_handle:
        author_link = soup.find("a", href=re.compile(r"/@[\w\-]+/?$"))
        if author_link:
            match = re.search(r"/@([a-zA-Z0-9\-_]+)/?", author_link["href"])
            if match:
                author_handle = "@" + match.group(1)

    date_iso = None
    published_meta = get_meta_content(soup, "article:published_time")
    modified_meta = get_meta_content(soup, "article:modified_time")
    date_source_meta = published_meta or modified_meta
    if date_source_meta:
        try:
            date_iso = datetime.fromisoformat(date_source_meta.replace("Z", "+00:00")).date().isoformat()
        except ValueError:
            date_iso = None

    date_text = None
    page_text = soup.get_text(" ", strip=True)
    date_match = re.search(r"(Updated|Published)\s+([^\u00b7|]+?ago|[A-Za-z]+ \d{1,2},\s*\d{4})", page_text)
    if date_match:
        date_text = date_match.group(0).strip()

    if not date_iso and date_text:
        now = datetime.timezone.utcnow()
        relative = parse_relative_date(date_text, now)
        if relative:
            date_iso = relative.date().isoformat()
        else:
            absolute = parse_absolute_date(date_text)
            if absolute:
                date_iso = absolute.date().isoformat()

    return {
        "url": url,
        "slug": slug,
        "title": title or "",
        "category": category or "",
        "author_handle": author_handle or "",
        "date_text": date_text or "",
        "date_iso": date_iso or "",
    }


# main 

def main():
    print("reading robots.txt ...")
    rules, sitemap_urls = get_robots_rules_and_sitemaps()

    print("looking for article URLs in the sitemap ...")
    urls = find_article_urls(rules, sitemap_urls, MAX_ARTICLES)
    print("found", len(urls), "candidate article URLs")

    articles = []
    for url in urls:
        html = fetch(url)
        if html is None:
            continue  
        try:
            info = get_article_info(url, html)
        except Exception as error:
            print("could not read data from", url, "-", error)
            continue
        articles.append(info)

    with open("techi_articles.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["url", "slug", "title", "category", "author_handle", "date_text", "date_iso"])
        for a in articles:
            writer.writerow([a["url"], a["slug"], a["title"], a["category"],
                              a["author_handle"], a["date_text"], a["date_iso"]])

    print("saved", len(articles), "articles to techi_articles.csv")


if __name__ == "__main__":
    main()