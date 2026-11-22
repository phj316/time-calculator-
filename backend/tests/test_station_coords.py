# 지도용 역 좌표 (/api/station-coords)
from main import station_coords


def test_station_coords_returns_known_stations_only():
    found = station_coords("홍대입구, 대화,없는역,홍대입구")
    assert set(found) == {"홍대입구", "대화"}
    lat, lng = found["홍대입구"]
    assert 37.5 < lat < 37.6 and 126.9 < lng < 127.0   # 서울 마포구 근처


def test_station_coords_empty():
    assert station_coords("") == {}
