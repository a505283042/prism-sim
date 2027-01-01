"""System-side online weather, no IP lookup. HTTPS calls occur on a daemon worker.
Open-Meteo (geocoding + current conditions); no weather or city guesses on failure.
"""
import json, math, queue, threading, time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

LABELS=("未知","晴","多云","阴","雨","雪","雾")
REFRESH_SECONDS=900
RETRY_SECONDS=300
STALE_SECONDS=3600
def request_json(endpoint,params):
    url=endpoint+"?"+urlencode(params)
    req=Request(url,headers={"User-Agent":"PrismOS-S31-Weather/1"})
    with urlopen(req,timeout=8) as response:
        raw=response.read(65537)
    if len(raw)>65536:raise ValueError("weather response too large")
    data=json.loads(raw)
    if not isinstance(data,dict) or data.get("error"):raise ValueError("weather API error")
    return data

def locate(city,request=request_json):
    city=city.strip()
    if not city or len(city)>100:raise ValueError("请输入城市名称")
    result=request("https://geocoding-api.open-meteo.com/v1/search",{"name":city,"count":8,"language":"zh","format":"json"})
    locations=[]
    for row in result.get("results",[]):
        try:
            lat=float(row["latitude"]);lon=float(row["longitude"])
            if not(math.isfinite(lat) and math.isfinite(lon) and -90<=lat<=90 and -180<=lon<=180):continue
            display=", ".join(dict.fromkeys(str(row[k]) for k in ("name","admin1","country") if row.get(k)))
            if display:locations.append({"name":display,"latitude":lat,"longitude":lon})
        except (TypeError,ValueError,KeyError):continue
    if not locations:raise ValueError("未找到城市，请使用城市英文名或更准确的名称")
    return locations

def map_code(code):
    if type(code) is not int:return 0
    if code in (0,1):return 1
    if code==2:return 2
    if code==3:return 3
    if code in (45,48):return 6
    if code in (71,73,75,77,85,86):return 5
    if code in (51,53,55,56,57,61,63,65,66,67,80,81,82,95,96,97,99):return 4
    return 0
def current(location,request=request_json):
    data=request("https://api.open-meteo.com/v1/forecast",
                 {"latitude":location["latitude"],"longitude":location["longitude"],"current":"weather_code,temperature_2m","forecast_days":1})
    row=data.get("current",{})
    weather=map_code(row.get("weather_code"))
    if not weather:raise ValueError("未知天气代码")
    temp=row.get("temperature_2m")
    if type(temp) not in (int,float) or not math.isfinite(temp):temp=None
    return weather,temp

class WeatherService:
    def __init__(self,path,offline=False,clock=time.monotonic):
        self.path=Path(path);self.offline=offline;self.clock=clock;self.results=queue.Queue()
        self.city=None;self.weather=0;self.temperature=None;self.timestamp=None;self.next=0;self.generation=0;self.busy=False
        try:
            v=json.loads(self.path.read_text(encoding="utf-8"))
            lat=float(v["latitude"]);lon=float(v["longitude"])
            if not isinstance(v["name"],str) or not v["name"] or not(-90<=lat<=90 and -180<=lon<=180):raise ValueError("invalid city")
            self.city={"name":v["name"],"latitude":lat,"longitude":lon}
        except (OSError,ValueError,TypeError,KeyError):pass

    def _submit(self,kind,fn,arg):
        if self.busy or self.offline:return False
        self.busy=True;generation=self.generation
        def worker():
            try:self.results.put((generation,kind,fn(arg),None))
            except Exception as exc:self.results.put((generation,kind,None,str(exc)))
        threading.Thread(target=worker,daemon=True,name="prism-weather").start()
        return True
    def search(self,city):
        return self._submit("cities",locate,city)
    def choose(self,city):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        tmp=self.path.with_suffix(".tmp");tmp.write_text(json.dumps(city,ensure_ascii=False),encoding="utf-8");tmp.replace(self.path)
        self.city=city;self.weather=0;self.temperature=None;self.timestamp=None;self.next=0;self.generation+=1
    def tick(self):
        now=self.clock();event=None
        try:
            generation,kind,value,error=self.results.get_nowait();self.busy=False
            if generation==self.generation:
                if kind=="weather":
                    if error:self.next=now+RETRY_SECONDS
                    else:
                        self.weather,self.temperature=value;self.timestamp=now;self.next=now+REFRESH_SECONDS
                event=(kind,value,error)
        except queue.Empty:pass
        if self.timestamp is not None and now-self.timestamp>STALE_SECONDS:
            self.weather=0;self.temperature=None
        if self.city and not self.busy and now>=self.next and not (event and event[0]=="cities"):
            self._submit("weather",current,self.city)
        return event


def display_snapshot(service, override=-1):
    """Resolve display-only test conditions; never change service/city state."""
    if 0 <= override < len(LABELS):
        return f"测试天气 · {LABELS[override]}（非真实天气）", (override,-999,1)
    name=service.city["name"] if service.city else "未设置城市"
    temp="" if service.temperature is None else f" {service.temperature:.0f}°C"
    temperature=round(service.temperature) if service.temperature is not None else -999
    if not -100 <= temperature <= 100:temperature=-999
    return f"{name} · {LABELS[service.weather]}{temp}", (service.weather,temperature,int(service.city is not None))
