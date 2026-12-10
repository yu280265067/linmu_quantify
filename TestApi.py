from DrissionPage import ChromiumPage

page = ChromiumPage()                     # 自动找系统 Chrome
page.get("https://www.tgb.cn/ticai/detail/290")
print(page.title, page.url)