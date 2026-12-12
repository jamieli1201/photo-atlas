"""Geometric recovery is optional and requires neither model weights nor a GPU."""
import base64
from io import BytesIO
import pytest
from PIL import Image

from photo_atlas import demo, library
from photo_atlas.__main__ import main

np = pytest.importorskip("numpy")
cv = pytest.importorskip("cv2")
from photo_atlas import geometry


def texture(seed):
    rng = np.random.default_rng(seed)
    image = np.full((480, 720, 3), 235, np.uint8)
    for _ in range(320):
        x, y = rng.integers([15,15],[705,465])
        color = tuple(map(int, rng.integers(0,180,3)))
        cv.circle(image,(int(x),int(y)),int(rng.integers(3,14)),color,-1)
    return image


def jpeg(image):
    return cv.imencode(".jpg", image, [cv.IMWRITE_JPEG_QUALITY, 93])[1].tobytes()


@pytest.mark.parametrize("angle,scale,dx", [(0,1,76),(5,1.04,-28),(-8,.92,20)])
def test_transform_recovers_pixels_and_overlap(angle, scale, dx):
    original = texture(4)
    matrix = cv.getRotationMatrix2D((360,240),angle,scale)
    matrix[0,2] += dx
    moved = cv.warpAffine(original,matrix,(720,480))
    result = geometry.align(jpeg(original),jpeg(moved))
    assert result["aligned"] and result["inliers"] > 30
    img = np.asarray(Image.open(BytesIO(base64.b64decode(result["image"].split(",")[1]))))
    assert img.shape == (480,720,4)
    mask = img[:,:,3] == 255
    assert 75 < result["overlap"] < 99
    assert abs(mask.mean()*100-result["overlap"]) < .1
    if not angle:
        assert result["overlap"] == pytest.approx(100*(720-dx)/720, abs=.5)
    # Verify the transform direction on actual pixel data, avoiding border interpolation.
    valid = cv.erode(mask.astype(np.uint8), np.ones((9,9),np.uint8)).astype(bool)
    error = np.abs(img[:,:,:3][:,:,::-1].astype(float)-original)
    assert error[valid].mean() < 8


def test_reject_parallax_and_moving_foreground():
    a = texture(25)
    for boundary in (240, 380):
        b = a.copy()
        b[boundary:] = np.roll(b[boundary:],52,axis=1)
        result = geometry.align(jpeg(a),jpeg(b))
        assert not result["aligned"] and "image" not in result


def test_distortion_low_overlap_and_unrelated():
    image = texture(23)
    for matrix in ([[1,0,394],[0,1,0]],[[1,.43,-90],[0,1,0]],[[.58,0,0],[0,1,0]]):
        other = cv.warpAffine(image,np.float32(matrix),(720,480))
        assert not geometry.align(jpeg(image),jpeg(other))["aligned"]
    for other in (texture(20), np.zeros_like(image)):
        assert not geometry.align(jpeg(image),jpeg(other))["aligned"]


def test_demo_alignment_reads_only_previews(tmp_path):
    main(["--library",str(tmp_path),"demo","--offline","--explorer","--no-serve"])
    db = tmp_path / "demo-explorer-offline-v6/library"
    rows = library.review(db)["items"]
    ids = {row["name"]:row["id"] for row in rows}
    keys = {"first":ids["Phone-5a.jpg"],"second":ids["Return-11.jpg"]}
    original = {p:p.read_bytes() for p in db.parent.rglob("*.jpg")}
    before = [library.preview(db,key) for key in keys.values()]
    assert geometry.compare(db,keys)["aligned"]
    assert not geometry.compare(db,dict(keys,second=ids["Return-10.jpg"]))["aligned"]
    for invalid in (True,keys["first"],0,10**30,222222):
        with pytest.raises(ValueError):
            geometry.compare(db,dict(keys,second=invalid))
    assert all(p.read_bytes() == data for p,data in original.items())
    assert before == [library.preview(db,key) for key in keys.values()]
