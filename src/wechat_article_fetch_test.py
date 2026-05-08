import requests
from bs4 import BeautifulSoup
import pandas as pd

def fetch_wechat_article(url):
    """
    抓取微信公众号文章内容，包括标题、作者、发布时间、正文。
    """
    headers = {
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/90.0.4430.212 Safari/537.36'
    }
    resp = requests.get(url, headers=headers)
    resp.encoding = 'utf-8'
    if resp.status_code != 200:
        print(f"请求失败: {resp.status_code}")
        return None
    soup = BeautifulSoup(resp.text, 'html.parser')
    # 标题
    title = soup.find('h2', class_='rich_media_title')
    title = title.get_text(strip=True) if title else ''
    # 作者
    author = soup.find('a', class_='rich_media_meta rich_media_meta_link rich_media_meta_nickname')
    author = author.get_text(strip=True) if author else ''
    # 发布时间
    publish_time = soup.find('em', id='publish_time')
    publish_time = publish_time.get_text(strip=True) if publish_time else ''
    # 正文
    content = soup.find('div', class_='rich_media_content')
    content = content.get_text(strip=True) if content else ''
    return {
        'title': title,
        'author': author,
        'publish_time': publish_time,
        'content': content
    }

if __name__ == '__main__':
    # 示例公众号文章链接（请替换为真实可访问的链接）
    url = 'https://mp.weixin.qq.com/s?__biz=MzA3MzI4MjgzMw==&mid=2650899947&idx=1&sn=xxxxxx'
    data = fetch_wechat_article(url)
    if data:
        df = pd.DataFrame([data])
        print(df)
    else:
        print('抓取失败')
