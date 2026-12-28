import tempfile, unittest
from pathlib import Path
from weather_service import WeatherService, locate, current, map_code
class WeatherTests(unittest.TestCase):
    def test_codes(self):
        for weather,codes in [(1,[0,1]),(2,[2]),(3,[3]),(4,[51,61,81,95]),(5,[71,77,86]),(6,[45,48]),(0,[100,-1,"0"])]:
            for code in codes:self.assertEqual(map_code(code),weather)
    def test_location_and_weather(self):
        def geo(url,args):
            self.assertIn("geocoding",url);self.assertEqual(args["name"],"Taipei")
            return {"results":[{"name":"台北","country":"台湾","latitude":25.03,"longitude":121.56},{"name":"invalid","latitude":999,"longitude":1}]}
        cities=locate("Taipei",geo);self.assertEqual(len(cities),1)
        def weather(url,args):
            self.assertEqual(args["latitude"],25.03);self.assertIn("weather_code",args["current"])
            return {"current":{"weather_code":61,"temperature_2m":18}}
        self.assertEqual(current(cities[0],weather),(4,18))
        self.assertRaises(ValueError,current,cities[0],lambda *a:{"current":{"weather_code":123}})
    def test_persist_expiry(self):
        with tempfile.TemporaryDirectory() as t:
            f=Path(t)/"city.json";clock=[100];svc=WeatherService(f,offline=True,clock=lambda:clock[0])
            self.assertEqual(svc.weather,0)
            svc.choose({"name":"Test","latitude":1.0,"longitude":2.0})
            self.assertEqual(WeatherService(f,offline=True).city["name"],"Test")
            svc.results.put((svc.generation,"weather",(4,20),None));svc.tick()
            self.assertEqual(svc.weather,4)
            clock[0]+=3601;svc.tick();self.assertEqual(svc.weather,0)
            svc.results.put((svc.generation,"weather",None,"offline"));svc.tick()
            self.assertEqual(svc.weather,0)
if __name__=="__main__":unittest.main()
