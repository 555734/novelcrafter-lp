#!/usr/bin/env python3
import argparse,csv,hashlib,io,re,time
from collections import deque
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
from urllib.parse import urljoin,urlparse,urldefrag
import requests
from bs4 import BeautifulSoup
from PIL import Image

HOSTS={"newsroom.tiktok.com","www.bytedance.com","bytedance.com","seed.bytedance.com","jobs.bytedance.com"}
SEEDS=["https://newsroom.tiktok.com/?lang=en","https://newsroom.tiktok.com/?lang=ja-JP","https://www.bytedance.com/en/","https://seed.bytedance.com/en/","https://jobs.bytedance.com/en/blog"]
KEYS=["tiktok","douyin","toutiao","musical","bytedance","creator","shop","live","music","algorithm","recommend","safety","ai","seed","seedance","doubao","history","data","privacy","search","commerce"]
UA={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36","Accept-Language":"en-US,en;q=0.9,ja;q=0.8"}

def canon(u): return urldefrag(u)[0].strip()
def page_ok(u):
    try:
        p=urlparse(u); return p.scheme in("http","https") and p.hostname in HOSTS and not p.path.lower().endswith((".pdf",".zip",".mp4",".js",".css",".xml"))
    except:return False
def score(u):
    x=u.lower(); s=20 if "newsroom.tiktok.com" in x else 0
    s+=18 if "bytedance.com/en/news" in x else 0; s+=15 if "seed.bytedance.com" in x else 0
    return s+sum(2 for k in KEYS if k in x)
def iu(v,base):
    if not v or v.startswith(("data:","blob:")): return None
    if v.startswith("//"): v="https:"+v
    u=canon(urljoin(base,v.strip().strip('"\'')))
    return u if u.startswith(("http://","https://")) else None
def srcset(v,base):
    return [x for x in [iu(p.strip().split(" ")[0],base) for p in (v or "").split(",")] if x]
def extract(html,page):
    s=BeautifulSoup(html,"html.parser"); title=s.title.string.strip() if s.title and s.title.string else ""
    imgs=[]
    for im in s.find_all("img"):
        alt=(im.get("alt") or "").strip()
        for a in("src","data-src","data-lazy-src","data-original"):
            u=iu(im.get(a),page)
            if u: imgs.append((u,alt,a))
        for a in("srcset","data-srcset"):
            imgs += [(u,alt,a) for u in srcset(im.get(a),page)]
    for m in s.find_all("meta"):
        k=(m.get("property") or m.get("name") or "").lower()
        if k in("og:image","og:image:url","twitter:image","twitter:image:src"):
            u=iu(m.get("content"),page)
            if u: imgs.append((u,"",k))
    for so in s.find_all("source"):
        imgs += [(u,"","source") for u in srcset(so.get("srcset"),page)]
    # modern sites often embed CDN URLs in JSON
    for m in re.finditer(r'https?:\\?/\\?/[^\"\'<> ]+?\\.(?:png|jpe?g|webp|avif)(?:\\?[^\"\'<> ]*)?',html,re.I):
        u=iu(m.group(0).replace("\\/","/"),page)
        if u: imgs.append((u,"","embedded"))
    links=[]
    for a in s.find_all("a",href=True):
        u=canon(urljoin(page,a["href"]))
        if page_ok(u): links.append(u)
    return title,imgs,links

def valid(data):
    if len(data)<6000:return None
    try:
        im=Image.open(io.BytesIO(data)); im.load(); w,h=im.size
        if w<240 or h<120 or w*h<70000:return None
        return w,h
    except:return None
def dl(session,c):
    url,page,title,alt,kind=c
    try:
        r=session.get(url,headers={**UA,"Referer":page},timeout=22,allow_redirects=True)
        if r.status_code!=200:return None
        v=valid(r.content)
        if not v:return None
        return r.content,hashlib.sha256(r.content).hexdigest(),v[0],v[1],r.url,page,title,alt,kind,r.headers.get("content-type","")
    except:return None
def ext(ct,url):
    ct=ct.lower(); p=urlparse(url).path.lower()
    if "png" in ct:return ".png"
    if "webp" in ct:return ".webp"
    if "avif" in ct:return ".avif"
    if "jpeg" in ct:return ".jpg"
    for x in(".png",".jpg",".jpeg",".webp",".avif"):
        if p.endswith(x):return ".jpg" if x==".jpeg" else x
    return ".jpg"
def slug(s):
    s=re.sub(r"\s+","_",(s or "").strip()); s=re.sub(r"[^0-9A-Za-zぁ-んァ-ヶ一-龠_-]","_",s); return (re.sub(r"_+","_",s).strip("_")[:60] or "asset")

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--target",type=int,default=1000); ap.add_argument("--max-pages",type=int,default=1200); ap.add_argument("--out",default="tiktok_assets"); a=ap.parse_args()
    out=Path(a.out); idir=out/"images"; idir.mkdir(parents=True,exist_ok=True)
    session=requests.Session(); q=deque(SEEDS); queued=set(SEEDS); seen=set(); cand=[]; ckeys=set(); pages=[]
    while q and len(seen)<a.max_pages:
        page=q.popleft()
        if page in seen:continue
        seen.add(page)
        try:
            r=session.get(page,headers=UA,timeout=20)
            if r.status_code!=200:continue
            title,imgs,links=extract(r.text,page); pages.append((page,title,len(imgs)))
            for u,alt,k in imgs:
                key=(u,page)
                if key not in ckeys: ckeys.add(key); cand.append((u,page,title,alt,k))
            for u in sorted(set(links),key=lambda x:(-score(x),x)):
                if u not in queued and u not in seen:queued.add(u);q.append(u)
            if len(seen)%50==0:print("pages",len(seen),"candidates",len(cand),flush=True)
            time.sleep(.03)
        except:pass
    cand.sort(key=lambda c:(-score(c[1]),-(1 if c[3] else 0)))
    rows=[]; shas=set(); n=0
    for pos in range(0,len(cand),180):
        if n>=a.target:break
        batch=cand[pos:pos+180]
        with ThreadPoolExecutor(max_workers=14) as ex:
            fs=[ex.submit(dl,session,c) for c in batch]
            for f in as_completed(fs):
                z=f.result()
                if not z:continue
                data,sha,w,h,url,page,title,alt,kind,ct=z
                if sha in shas:continue
                shas.add(sha);n+=1; fn=f"{n:04d}_{slug(alt or title)}_{sha[:8]}{ext(ct,url)}"; (idir/fn).write_bytes(data)
                rows.append([n,"images/"+fn,w,h,page,title,url,alt,kind,sha])
                if n%50==0:print("saved",n,flush=True)
                if n>=a.target:break
    with (out/"manifest.csv").open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f);w.writerow(["asset_id","file","width","height","source_page","page_title","image_url","alt","kind","sha256"]);w.writerows(rows)
    with (out/"pages.csv").open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f);w.writerow(["page_url","title","candidate_count"]);w.writerows(pages)
    (out/"SUMMARY.txt").write_text(f"assets={n}\npages_crawled={len(seen)}\nimage_candidates={len(cand)}\ntarget={a.target}\n",encoding="utf-8")
    print((out/"SUMMARY.txt").read_text(),flush=True)
if __name__=="__main__":main()
