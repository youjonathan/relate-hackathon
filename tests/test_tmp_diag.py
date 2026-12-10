from test_screen_video_pins import *


def test_diag():
    out = run_app({"hash": "#/video", "answers": {"/api/video": pinned_cut(), "/api/switches": {"pins": True}, "/api/pins": {"pictures": [], "pins": []}}}, LAYER, VIDEO)
    i = out["screen"].find("vd-wrap")
    raise AssertionError("DIAG hash=%r fetched=%r at=%r around=%r" % (out["hash"], out["fetched"], i, out["screen"][max(0, i - 200):i + 200]))
