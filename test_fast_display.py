import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np
from deadlockcoach.display import normalize, supported
from deadlockcoach.hud import AdaptiveReader
from launch_fastcoach import wait_ready


class Display(unittest.TestCase):
    def test_monitor_recommendations(self):
        from setup_devices import recommendation
        for size in [(1920, 1080), (2560, 1440), (3840, 2160), (1366, 768)]:
            self.assertIn("native", recommendation(*size))
        for size, expected in [((3440, 1440), "2560x1440"), ((5120, 1440), "2560x1440"),
                               ((1920, 1200), "1920x1080"), ((1080, 1920), "no supported")]:
            self.assertIn(expected, recommendation(*size))

    def test_normalize_coordinates(self):
        for w,h in [(1280,720),(1366,768),(1920,1080),(2560,1440),(3840,2160)]:
            a = np.zeros((h,w,4),np.uint8)
            for x,y in ((1920,60),(1050,1400),(3320,1600),(670,116)):
                cv2.circle(a,(round(x*w/3840),round(y*h/2160)),5,(150,90,40,255),-1)
            b = normalize(a)
            self.assertEqual(b.shape,(2160,3840,4))
            for x,y in ((1920,60),(1050,1400),(3320,1600),(670,116)):
                self.assertGreater(b[y,x,0],100)
            if w == 3840:
                self.assertIs(b,a)

    def test_black_bars_and_wrong_layout(self):
        for h,w in [(1080,2560),(1200,1920)]:
            frame = np.zeros((h,w,3),np.uint8)
            y,x = (h-1080)//2,(w-1920)//2
            frame[y:y+1080,x:x+1920] = 120
            self.assertEqual(normalize(frame).shape,(2160,3840,3))
            frame[:] = 120
            self.assertIs(frame, normalize(frame))
            self.assertEqual(AdaptiveReader("digits.npz").read(frame)["status"],"unsupported_size")
        self.assertFalse(supported(None))
        self.assertFalse(supported([640,360]))

    @patch("launch_fastcoach.time.sleep")
    @patch("launch_fastcoach.read_state")
    def test_only_own_advancing_observer(self, read, sleep):
        proc = Mock(pid=12)
        proc.poll.return_value = None
        base = dict(mode="practice", live=True, observation={"clock":0},session="current")
        read.side_effect = [dict(base,observer_pid=pid,sample=n)
                            for pid,n in [(8,1),(8,2),(12,1),(12,1),(12,2)]]
        self.assertEqual(wait_ready(proc,None)["sample"],2)
        self.assertEqual(read.call_count,5)

    @unittest.skipUnless(Path("private/fast/lash-181.jpg").is_file(), "optional local replay")
    def test_scaled_clock(self):
        reader = AdaptiveReader("digits.npz")
        for clock in (181,202):
            frame = cv2.imread(f"private/fast/lash-{clock}.jpg")
            for shape in [(1920,1080),(2560,1440)]:
                row = reader.read(cv2.resize(frame,shape,interpolation=cv2.INTER_CUBIC))
                self.assertEqual(row["clock"],clock)
