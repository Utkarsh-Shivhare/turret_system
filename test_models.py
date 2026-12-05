"""Quick check of the three drone models (v1, v2 and the Haar cascade) on an
image, a folder of images, a video file, a camera index or an RTSP stream.

All three models go through the same code (results = model(frame, ...)), which
also shows that the Haar cascade can replace a YOLO model without changing the
code around it.

    python test_models.py --source samples                            # all three models on the sample pictures
    python test_models.py --model haar --source clip.mp4              # one model, saves a video
    python test_models.py --model v1 --source rtsp://... --show       # live window, q to quit

For each picture it opens a window with the models side by side (the full
frame with the boxes, and a close-up of the strongest box); press a key for the
next picture. Everything is also saved to test_output/. Add --no-window to only
save.
"""
import argparse
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "paper_implementation_haar_cascade"))
OUT_DIR = HERE / "test_output"

# The settings we recommend for each model (see README.md).
MODELS = {
    "v1": dict(path=HERE / "v1" / "best.pt", imgsz=960, conf=0.5,
               label="v1  (YOLO, v1/best.pt)"),
    "v2": dict(path=HERE / "v2" / "best1.pt", imgsz=960, conf=0.75,
               label="v2  (YOLO, v2/best1.pt)"),
    "haar": dict(path=HERE / "paper_implementation_haar_cascade" / "haar_cascade.xml",
                 imgsz=960, conf=0.5,                  # the Haar cascade ignores imgsz and conf
                 label="paper implementation  (Haar cascade)"),
}
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".bmp")
MAX_WINDOWS = 5          # a folder with more pictures than this is only saved, not shown
GREEN, YELLOW, WHITE, DARK = (0, 220, 0), (0, 215, 255), (255, 255, 255), (40, 40, 40)


def load(name):
    p = MODELS[name]["path"]
    if name == "haar":
        from haar_detector import HaarDroneModel
        return HaarDroneModel(p)
    from ultralytics import YOLO
    return YOLO(str(p))


def predict(model, name, frame):
    cfg = MODELS[name]
    t0 = time.perf_counter()
    r = model(frame, imgsz=cfg["imgsz"], conf=cfg["conf"], verbose=False)[0]   # same call for all three
    return r, (time.perf_counter() - t0) * 1000


def boxes_of(r):
    """[(x1, y1, x2, y2, conf), ...] strongest first."""
    rows = [(*xyxy, c) for xyxy, c in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist())]
    return sorted(rows, key=lambda b: -b[4])


def draw(frame, boxes, class_name="drone", thickness=2, scale=0.5):
    out = frame.copy()
    for x1, y1, x2, y2, conf in boxes:
        cv2.rectangle(out, (int(x1), int(y1)), (int(x2), int(y2)), GREEN, thickness)
        cv2.putText(out, f"{class_name} {conf:.2f}", (int(x1), max(14, int(y1) - 5)),
                    cv2.FONT_HERSHEY_SIMPLEX, scale, GREEN, 1, cv2.LINE_AA)
    return out


# ---------------------------------------------------------------- picture sheet

def _text_bar(width, height, lines, color=WHITE, scale=0.6):
    bar = np.full((height, width, 3), DARK, np.uint8)
    y = 24
    for text in lines:
        cv2.putText(bar, text, (12, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1, cv2.LINE_AA)
        y += 24
    return bar


def column(frame, r, name, col_w=560):
    """One model's column: title, full frame with boxes, close-up of the strongest box."""
    H, W = frame.shape[:2]
    boxes = boxes_of(r)
    s = col_w / W
    panel_h = int(round(H * s))
    full = cv2.resize(frame, (col_w, panel_h), interpolation=cv2.INTER_AREA)
    if boxes:
        # close-up area: 16:9, at least 5x the box, at least 160x90 px of the frame
        x1, y1, x2, y2, _ = boxes[0]
        cw = min(W, max(160.0, 5 * (x2 - x1), 5 * (y2 - y1) * 16 / 9))
        ch = min(H, cw * 9 / 16)
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        zx1 = int(min(max(0, cx - cw / 2), W - cw))
        zy1 = int(min(max(0, cy - ch / 2), H - ch))
        zx2, zy2 = int(zx1 + cw), int(zy1 + ch)
        crop = frame[zy1:zy2, zx1:zx2]
        fx, fy = col_w / crop.shape[1], panel_h / crop.shape[0]
        zoom = cv2.resize(crop, (col_w, panel_h), interpolation=cv2.INTER_LINEAR)
        moved = [((bx1 - zx1) * fx, (by1 - zy1) * fy, (bx2 - zx1) * fx, (by2 - zy1) * fy, c)
                 for bx1, by1, bx2, by2, c in boxes]
        zoom = draw(zoom, moved, thickness=2, scale=0.7)
        # on the small full frame: the boxes, plus a yellow outline of the close-up area
        full = draw(full, [(a * s, b * s, c * s, d * s, k) for a, b, c, d, k in boxes], thickness=2, scale=0.45)
        cv2.rectangle(full, (int(zx1 * s), int(zy1 * s)), (int(zx2 * s), int(zy2 * s)), YELLOW, 1)
        zoom_note = f"close-up ({fx:.1f}x) of the yellow area"
        found = f"{len(boxes)} box" if len(boxes) == 1 else f"{len(boxes)} boxes"
    else:
        zoom = np.full((panel_h, col_w, 3), (90, 90, 90), np.uint8)
        cv2.putText(zoom, "no drone found", (col_w // 2 - 110, panel_h // 2), cv2.FONT_HERSHEY_SIMPLEX,
                    0.9, WHITE, 2, cv2.LINE_AA)
        zoom_note, found = "no close-up", "no drone found"
    title = _text_bar(col_w, 58, [MODELS[name]["label"], found])
    details = [f"box {i + 1}: x1={b[0]:.0f} y1={b[1]:.0f} x2={b[2]:.0f} y2={b[3]:.0f}  conf={b[4]:.2f}"
               for i, b in enumerate(boxes[:3])] or ["(no boxes)"]
    info = _text_bar(col_w, 30 + 24 * len(details), [zoom_note, *details], scale=0.5)
    gap = np.full((6, col_w, 3), DARK, np.uint8)
    return np.vstack([title, full, gap, zoom, info])


def sheet(frame, results, stem, saved_to):
    cols = [column(frame, r, name) for name, r in results]
    h = max(c.shape[0] for c in cols)
    cols = [np.vstack([c, np.full((h - c.shape[0], c.shape[1], 3), DARK, np.uint8)]) for c in cols]
    sep = np.zeros((h, 8, 3), np.uint8)
    body = cols[0]
    for c in cols[1:]:
        body = np.hstack([body, sep, c])
    head = _text_bar(body.shape[1], 36, [f"{stem}: each model should put one green box on the drone"], scale=0.65)
    foot = _text_bar(body.shape[1], 34, [f"Press any key or close this window to go on.   Saved: {saved_to}"],
                     color=(200, 200, 200), scale=0.5)
    return np.vstack([head, body, foot])


def _screen_size():
    try:
        import tkinter
        root = tkinter.Tk()
        root.withdraw()
        size = root.winfo_screenwidth(), root.winfo_screenheight()
        root.destroy()
        return size
    except Exception:
        return 1280, 720


def show_window(img, title, saved_to):
    """Shows img in a window that fits the screen. Returns False if no window could be opened."""
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        print(f"No screen found (running over SSH?), so no window. Open the picture instead: {saved_to}")
        return False
    try:
        sw, sh = _screen_size()
        k = min(1.0, 0.92 * sw / img.shape[1], 0.85 * sh / img.shape[0])
        cv2.namedWindow(title, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(title, int(img.shape[1] * k), int(img.shape[0] * k))
        cv2.imshow(title, img)
        try:
            cv2.setWindowProperty(title, cv2.WND_PROP_TOPMOST, 1)     # in front of other windows
        except cv2.error:
            pass
        while cv2.getWindowProperty(title, cv2.WND_PROP_VISIBLE) >= 1:
            if cv2.waitKey(100) != -1:
                break
        cv2.destroyAllWindows()
        return True
    except cv2.error:
        print(f"Could not open a window. Open the picture instead: {saved_to}")
        return False


# ---------------------------------------------------------------- runs

def image_files(source):
    p = Path(str(source))
    if p.is_dir():
        return [f for f in sorted(p.iterdir()) if f.suffix.lower() in IMAGE_EXTS]
    if str(source).lower().endswith(IMAGE_EXTS):
        return [p]
    return None


def run_images(names, files, window):
    OUT_DIR.mkdir(exist_ok=True)
    models = {n: load(n) for n in names}
    stats = {n: dict(n=0, hit=0, box=0, ms=[]) for n in names}
    sheets = []
    for f in files:
        frame = cv2.imread(str(f))
        if frame is None:
            print(f"cannot read {f}")
            continue
        results = []
        for n in names:
            r, ms = predict(models[n], n, frame)
            boxes = boxes_of(r)
            for x1, y1, x2, y2, c in boxes:
                print(f"  {n}: {f.stem}  box x1={x1:.0f} y1={y1:.0f} x2={x2:.0f} y2={y2:.0f}  conf={c:.2f}")
            if not boxes:
                print(f"  {n}: {f.stem}  no drone found")
            cv2.imwrite(str(OUT_DIR / f"{n}_{f.stem}.jpg"), draw(frame, boxes, r.names[min(r.names)]))
            st = stats[n]
            st["n"] += 1
            st["hit"] += bool(boxes)
            st["box"] += len(boxes)
            st["ms"].append(ms)
            results.append((n, r))
        saved_to = OUT_DIR / f"{f.stem}_results.jpg"
        img = sheet(frame, results, f.stem, saved_to.relative_to(HERE))
        cv2.imwrite(str(saved_to), img)
        sheets.append((img, saved_to))
    for n in names:
        st = stats[n]
        if st["n"]:
            ms = st["ms"]
            speed = (f"{np.mean(ms[1:]):.0f} ms per image" if len(ms) > 1
                     else f"{ms[0]:.0f} ms (first image, includes loading)")
            print(f"{n}: {st['n']} image(s), {st['hit']} with a drone box, {st['box']} boxes, {speed}")
    print(f"saved to {OUT_DIR}")
    if sheets and window:
        if len(sheets) <= MAX_WINDOWS:
            for i, (img, saved_to) in enumerate(sheets, 1):
                title = "Drone model check" + (f" ({i} of {len(sheets)})" if len(sheets) > 1 else "")
                if not show_window(img, title, saved_to):
                    break
        else:
            print(f"(more than {MAX_WINDOWS} pictures, so no windows: see the *_results.jpg files in {OUT_DIR})")


def run_video(name, args):
    model = load(name)
    OUT_DIR.mkdir(exist_ok=True)
    s = str(args.source)
    cap = cv2.VideoCapture(int(s) if s.isdigit() else s)
    if not cap.isOpened():
        sys.exit(f"cannot open {s}")
    stem = f"camera{s}" if s.isdigit() else Path(s).stem
    writer, n, n_hit, n_box, ms = None, 0, 0, 0, []
    while not (args.max_frames and n >= args.max_frames):
        ok, frame = cap.read()
        if not ok:
            break
        r, t = predict(model, name, frame)
        boxes = boxes_of(r)
        ms.append(t)
        n += 1
        n_box += len(boxes)
        n_hit += bool(boxes)
        vis = draw(frame, boxes, r.names[min(r.names)])
        if args.show:
            cv2.imshow(name, vis)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
        else:
            if writer is None:
                h, w = vis.shape[:2]
                writer = cv2.VideoWriter(str(OUT_DIR / f"{name}_{stem}.mp4"), cv2.VideoWriter_fourcc(*"mp4v"),
                                         25, (w, h))
            writer.write(vis)
    cap.release()
    if writer:
        writer.release()
    if args.show:
        cv2.destroyAllWindows()
    if n:
        speed = f"{np.mean(ms[1:]):.0f} ms per frame" if n > 1 else f"{ms[0]:.0f} ms (first frame, includes loading)"
        print(f"{name}: {n} frame(s), {n_hit} with a drone box, {n_box} boxes, {speed}")
    if not args.show:
        print(f"saved to {OUT_DIR}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", choices=["all", *MODELS], default="all")
    ap.add_argument("--source", required=True, help="image, folder of images, video, camera index or rtsp:// URL")
    ap.add_argument("--show", action="store_true", help="video/stream: show a live window instead of saving a video")
    ap.add_argument("--no-window", action="store_true", help="picture: only save the result, don't open a window")
    ap.add_argument("--max-frames", type=int, default=0, help="video/stream: stop after this many frames (0 = all)")
    args = ap.parse_args()
    names = list(MODELS) if args.model == "all" else [args.model]

    files = image_files(args.source)
    if files is not None:
        if not files:
            sys.exit(f"no pictures found in {args.source}")
        run_images(names, files, window=not args.no_window)
        return
    live = str(args.source).isdigit() or "://" in str(args.source)
    if live and len(names) > 1 and not args.max_frames:
        sys.exit("a camera or stream never ends: pick one model with --model, or add --max-frames")
    for name in names:
        run_video(name, args)


if __name__ == "__main__":
    main()
