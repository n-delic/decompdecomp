"""Bounded cache of validated saved files; no source is written to another location."""
import threading
from collections import OrderedDict


class FileCache:
    def __init__(self, limit=8*1024*1024):
        self.lock=threading.RLock()
        self.limit=limit
        self.bytes=0
        self.files=OrderedDict()
        self.sizes={}

    @staticmethod
    def key(path, info):
        return (str(path.absolute()),info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns,info.st_mode)

    def scan(self):
        return _Scan(self)

    def get(self, path, info):
        with self.lock:return self._get(path,info)

    def _get(self, path, info, protected=None):
        key=self.key(path,info)
        value=self.files.get(key)
        if value is not None:
            self.files.move_to_end(key)
            if protected is not None:protected.add(key)
        return value

    def put(self, path, info, text):
        with self.lock:self._put(path,info,text)

    def _put(self, path, info, text, protected=None):
        size=len(text.encode('utf-8'))
        if size>self.limit:return
        key=self.key(path,info)
        if protected is not None:
            # A sequential scan larger than the cache would otherwise evict
            # every warm file before reaching it on the next pass. Keep this
            # scan's hits/admissions; another scan can replace unused entries.
            old_size=self.sizes.get(key, 0)
            needed=self.bytes-old_size+size-self.limit
            if needed>0 and len(protected)>=len(self.files):return
            evict=[]
            for candidate in self.files:
                if needed<=0:break
                if candidate!=key and candidate not in protected:
                    evict.append(candidate)
                    needed-=self.sizes[candidate]
            if needed>0:return
            for candidate in evict:
                self.files.pop(candidate)
                self.bytes-=self.sizes.pop(candidate)
        if key in self.files:
            self.files.pop(key)
            self.bytes-=self.sizes.pop(key)
        self.files[key]=text
        self.sizes[key]=size
        self.bytes+=size
        if protected is not None:protected.add(key)
        while self.bytes>self.limit:
            evicted_key,_=self.files.popitem(last=False)
            self.bytes-=self.sizes.pop(evicted_key)


class _Scan:
    """Per-read admission policy; cache contents and byte limit remain shared."""
    def __init__(self, cache):
        self.cache=cache
        self.protected=set()

    def get(self, path, info):
        with self.cache.lock:return self.cache._get(path,info,self.protected)

    def put(self, path, info, text):
        with self.cache.lock:self.cache._put(path,info,text,self.protected)
