import unittest
from types import SimpleNamespace
from weather_service import display_snapshot
class WeatherOverride(unittest.TestCase):
    def test_test_weather_does_not_mutate_online_service(self):
        s=SimpleNamespace(city={"name":"Test city"},weather=2,temperature=18.5)
        for i in range(7):
            label,snapshot=display_snapshot(s,i)
            self.assertIn("测试天气",label)
            self.assertEqual(snapshot,(i,-999,1))
            self.assertEqual(s.weather,2)
            self.assertEqual(s.temperature,18.5)
        self.assertEqual(display_snapshot(s,-1)[1],(2,18,1))
        s.city=None;s.weather=0;s.temperature=None
        self.assertEqual(display_snapshot(s,-1)[1],(0,-999,0))
        self.assertEqual(display_snapshot(s,4)[1],(4,-999,1))
        self.assertIsNone(s.city)
if __name__=="__main__":unittest.main()
