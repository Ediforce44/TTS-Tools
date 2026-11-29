#!/usr/bin/env python3

# Copyright (c) 2026 Fritz Hund
# Permission is hereby granted, free of charge, to any person obtaining a copy of this software
# and associated documentation files (the “Software”), to deal in the Software without restriction,
# aincluding without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense,
# and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so,
# subject to the following conditions:
# 
# The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
# 
# THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED
# TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL
# THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT,
# TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.


import argparse
from pathlib import Path

import cv2
from tqdm import tqdm
import numpy as np
import math

EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp"}

INTERPOLATIONS = {
    "linear": cv2.INTER_LINEAR,
    "cubic": cv2.INTER_CUBIC,
    "area": cv2.INTER_AREA,
    "lanczos": cv2.INTER_LANCZOS4,
}

ASPECT_RATIOS = {
    "us_std":   1.554,
    "us_mini":  1.537,
    "eu_std":   1.559,
    "eu_mini":  1.511,
    "poker":    1.386,
}

def get_input_files(input_path):
    if input_path.is_file():
        files = [input_path]
    else:
        files = sorted(f for f in input_path.iterdir() if f.suffix.lower() in EXTENSIONS)
    if not files:
        print("No image files found.")
        return None

    return files


def create_output_dir(output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)


def export_image(img, output_dir, output_name, format):
    out_path = output_dir / f"{output_name}.{format}"
    if format in ("jpg", "jpeg"):
        cv2.imwrite(str(out_path), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
    else:
        cv2.imwrite(str(out_path), img)


def order_points(pts):
    """Sorts 4 points: top-left, top-right, bottom-right, bottom-left."""
    pts = np.array(pts, dtype="float32")
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array(
        [pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]],
        dtype="float32",
    )


def get_extraction_masks(img, lab_threshold=12, gray_threshold_inverse=70):
    """Combine LAB color detection and grayscale detection."""
    # --- LAB color detection ---
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    _, A, B = cv2.split(lab)

    border_a = np.concatenate([
        A[0, :], A[-1, :], A[:, 0], A[:, -1]
    ])
    border_b = np.concatenate([
        B[0, :], B[-1, :], B[:, 0], B[:, -1]
    ])

    bg_a = np.median(border_a)
    bg_b = np.median(border_b)

    distance = np.sqrt((A.astype(np.float32) - bg_a) ** 2 + (B.astype(np.float32) - bg_b) ** 2)

    lab_mask = np.where(distance > lab_threshold, 255, 0).astype(np.uint8)

    # --- Grayscale detection ---
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # Estimate background brightness
    border_gray = np.concatenate([
        gray[0, :], gray[-1, :],
        gray[:, 0], gray[:, -1]
    ])

    bg_gray = np.median(border_gray)

    # Detect dark pixels relative to background
    gray_threshold = max(0, bg_gray - gray_threshold_inverse)

    gray_mask = np.where(gray < gray_threshold, 255, 0).astype(np.uint8)

    # --- Combine both masks ---
    final_mask = cv2.bitwise_or(lab_mask, gray_mask)

    # --- Close small gaps ---
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))

    final_mask = cv2.morphologyEx(final_mask, cv2.MORPH_CLOSE, kernel, iterations=1)

    return final_mask, {"GRAY": gray_mask, "LAB": lab_mask}

def find_contours_of_components(img, mask, min_area_ratio, rows=6):
    contours, _ = cv2.findContours(
        mask,
        cv2.RETR_EXTERNAL,
        cv2.CHAIN_APPROX_SIMPLE
    )

    min_area = img.shape[0] * img.shape[1] * min_area_ratio

    contours = [
        c for c in contours
        if cv2.contourArea(c) >= min_area
    ]

    # Sort row by row
    row_height = img.shape[0] / rows

    def sort_key(c):
        x, y, _, h = cv2.boundingRect(c)
        return (round((y + h / 2) / row_height), x)

    return sorted(contours, key=sort_key)


def extract_component(img, contour, shrink, portrait, portrait_cc, rotate_180):
    """Cuts out a single card using a perspective transform."""
    rect = cv2.minAreaRect(contour)
    box = order_points(cv2.boxPoints(rect))
    tl, tr, br, bl = box

    width = int(round(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl))))
    height = int(round(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr))))
    target = np.array(
        [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]],
        dtype="float32",
    )
    matrix = cv2.getPerspectiveTransform(box, target)
    card = cv2.warpPerspective(img, matrix, (width, height), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)

    # Force portrait orientation (optional)
    if card.shape[1] > card.shape[0]:
        if portrait:
            card = cv2.rotate(card, cv2.ROTATE_90_CLOCKWISE)
        elif portrait_cc:
            card = cv2.rotate(card, cv2.ROTATE_90_COUNTERCLOCKWISE)

    # Trim a thin margin so no background remains at the edges
    if shrink > 0:
        h, w = card.shape[:2]
        card = card[shrink : h - shrink, shrink : w - shrink]

    if rotate_180:
        card = cv2.rotate(card, cv2.ROTATE_180)

    return card


def scale(img, width, height, interpolation_type):
    h, w = img.shape[:2]
    if (w, h) == (width, height):
        return img
    return cv2.resize(img, (width, height), interpolation=INTERPOLATIONS[interpolation_type])

def apply_overlay(card, overlay):
    if overlay is None:
        return card

    alpha = overlay[:, :, 3:4].astype(np.float32) / 255.0
    added = alpha * overlay[:, :, :3].astype(np.float32) + (1.0 - alpha) * card.astype(np.float32)
    new_card = np.clip(added, 0, 255).astype(np.uint8)
    return new_card

def apply_alpha_mask(card, mask):
    if mask is None:
        return card
    
    bgra = cv2.cvtColor(card, cv2.COLOR_BGR2BGRA)
    bgra[:, :, 3] = mask
    return bgra

def correct_black(card, threshold):
    if threshold == 0:
        return card

    bgr = card[:, :, :3]
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)

    mask = lab[:, :, 0] < threshold
    
    card[mask, :3] = 0

    return card

def get_max_sheet_indices(amount, pref_width, pref_height):
    if amount == (pref_width * pref_height - 1):
        return pref_width, pref_height

    for n in range(math.ceil(math.sqrt(amount)), 11):
        if amount <= ((n + 1) * min(n, 7) - 1):
            return n + 1, min(n, 7)

    return 10, 7

def add_card_to_sheet(sheet, card, pos):
    h, w = card.shape[:2]

    final_card = card

    if card.ndim == 3 and card.shape[2] == 4:
        alpha = card[:, :, 3:4].astype(np.float32) / 255.0
        background = sheet[pos[0] : pos[0] + h, pos[1] : pos[1] + w].astype(np.float32)
        blended = alpha * card[:, :, :3].astype(np.float32) + (1.0 - alpha) * background
        final_card = np.clip(blended, 0, 255).astype(np.uint8)
    
    sheet[pos[0] : pos[0] + h, pos[1] : pos[1] + w] = final_card

    return sheet


def command_extract(args):
    files = get_input_files(args.input)
    if files is None:
        return
            
    create_output_dir(args.output)
                      
    total_comp_extracted = 0
    for file in tqdm(files, desc="Scans processed"):
        scan = cv2.imread(str(file))
        if scan is None:
            tqdm.write(f"  Could not read {file.name}, skipped.")
            continue

        extraction_mask, debug_masks = get_extraction_masks(scan, args.threshold_lab, args.threshold_gray)
        contours = find_contours_of_components(scan, extraction_mask, args.min_area, args.rows)
        
        debug_img = None
        if args.debug:
            debug_img = scan.copy()
            for type, mask in debug_masks:
                export_image(mask, args.output, f"{file.stem}_DEBUG_{type}_MASK", args.format)
        
        for i, contour in enumerate(contours, start=1):   
            component = extract_component(scan, contour, args.shrink, args.portrait, args.portrait_cc, args.rotate)

            export_image(component, args.output, f"{file.stem}_{i:02d}", args.format)
            
            if debug_img is not None:
                box = cv2.boxPoints(cv2.minAreaRect(contour)).astype(int)
                cv2.drawContours(debug_img, [box], 0, (0, 255, 0), 6)
                x, y = box[0]
                cv2.putText(debug_img, str(i), (int(x), int(y) + 60), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 255), 5)
        
        if debug_img is not None:
            export_image(debug_img, args.output, f"{file.stem}_DEBUG", args.format)
        
        tqdm.write(f"{file.name}: {len(contours)} component(s) found")
        total_comp_extracted += len(contours)
    print(f"\nDone: {total_comp_extracted} components saved to '{args.output}'.")


def command_scale(args):
    files = get_input_files(args.input)
    if files is None:
        return
        
    create_output_dir(args.output)

    new_width = args.width
    new_height = args.height
    if new_height is None:
        new_height = math.ceil(new_width * ASPECT_RATIOS[args.ratio])

    print(f"  Size after scaling: {new_width}w {new_height}h")

    for file in tqdm(files, desc="Files scaled"):
        img = cv2.imread(str(file))
        if img is None:
            tqdm.write(f"  Could not read {file.name}, skipped.")
            continue

        img = scale(img, new_width, new_height, args.interpolation)

        export_image(img, args.output, f"{file.stem}_scaled", args.format)


def command_preprocess(args):
    files = get_input_files(args.input)
    if files is None:
        return
    
    create_output_dir(args.output)

    overlay = None
    alpha_mask = None
    
    if args.overlay:
        if args.overlay.is_file():
            overlay = cv2.imread(str(args.overlay), cv2.IMREAD_UNCHANGED)
            if overlay is None:
                print(f"Could not read overlay {args.overlay.name}.")
        else:
            print("Overlay image not found.")
    if args.alpha_mask:
        if args.alpha_mask.is_file():
            alpha_mask = cv2.imread(str(args.alpha_mask), cv2.IMREAD_GRAYSCALE)
            if alpha_mask is None:
                print(f"Could not read alpha mask {args.alpha_mask.name}.")
        else:
            print("Alpha mask not found.")

    for file in tqdm(files, desc="Files processed"):
        img = cv2.imread(str(file))
        if img is None:
            tqdm.write(f"  Could not read {file.name}, skipped.")
            continue

        overlay_scaled = None
        alpha_mask_scaled = None
        if not (overlay is None):
            overlay_scaled = scale(overlay, img.shape[1], img.shape[0], args.interpolation)
        if not (alpha_mask is None):
            alpha_mask_scaled = scale(alpha_mask, img.shape[1], img.shape[0], args.interpolation)
    
        img = correct_black(img, args.black_correction)
        img = apply_overlay(img, overlay_scaled)
        img = apply_alpha_mask(img, alpha_mask_scaled)

        export_image(img, args.output, f"{file.stem}_pp", args.format)


def command_build(args):
    files = get_input_files(args.input)
    if files is None:
        return

    create_output_dir(args.output)

    hidden_back = None
    if args.hidden_back:
        if args.hidden_back.is_file():
            hidden_back = cv2.imread(str(args.hidden_back), cv2.IMREAD_UNCHANGED)
            if hidden_back is None:
                print(f"Could not read hidden back {args.hidden_back.name}.")
        else:
            print("Hidden back image not found.")

    cards_per_sheet = args.row_width * args.column_height - 1
    files_chunked = [files[i:i + cards_per_sheet] for i in range(0, len(files), cards_per_sheet)]

    pbar_main = tqdm(files_chunked, desc="Build card sheet")
    for chunk in pbar_main:
        current_pos = (0, 0)
        max_width, max_height = get_max_sheet_indices(len(chunk), args.row_width, args.column_height)

        card_size = None
        for file in chunk:
            card = cv2.imread(str(file))
            if card is not None:
                card_size = (card.shape[0], card.shape[1])
                break

        if card_size is None:
            tqdm.write(f"  Could not read any file of chunk {pbar_main.n}, skipped.")
            continue

        base_sheet = np.full((card_size[0] * max_height, card_size[1] * max_width, 3), args.background, dtype=np.uint8)

        if hidden_back is not None:
            back_scaled = scale(hidden_back, card_size[1], card_size[0], cv2.INTER_CUBIC)
            base_sheet = add_card_to_sheet(base_sheet, back_scaled, ((max_height - 1) * card_size[0], (max_width - 1) * card_size[1]))

        for file in tqdm(chunk, desc="Add card to sheet", leave=False):
            card = cv2.imread(str(file), cv2.IMREAD_UNCHANGED)
            if card is None:
                tqdm.write(f"  Could not read {file.name}, skipped.")
                continue

            card_scaled = scale(card, card_size[1], card_size[0], cv2.INTER_CUBIC)

            base_sheet = add_card_to_sheet(base_sheet, card_scaled, (current_pos[0] * card_size[0], current_pos[1] * card_size[1]))

            if current_pos[1] >= (max_width - 1):
                current_pos = (current_pos[0], 0)
                current_pos = (current_pos[0] + 1, current_pos[1])
            else:
                current_pos = (current_pos[0], current_pos[1] + 1)

        export_image(base_sheet, args.output, f"deck_{pbar_main.n:02d}", args.format)


def check_rgb_values(value: str) -> int:
    n = int(value)
    if not 0 <= n <= 255:
        raise argparse.ArgumentTypeError(f"{n} has to be a number between 0 and 255")
    return n

def main():
    parser = argparse.ArgumentParser(description="Extract, straighten and preprocess cards/tokens from scans.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # extract command
    parser_extract = subparsers.add_parser("extract", help="Extract and straighten cards/tokens of the same type from a scan. Extracted cards/tokens are sorted the same way they are extracted (from top left to bottem right; row by row)")
    parser_extract.add_argument("input", type=Path, help="Folder with scans (or a single file)")
    parser_extract.add_argument("output", type=Path, help="Output folder for the individual cards/tokens")
    parser_extract.add_argument("--format", default="png", choices=["jpg", "jpeg", "png"], help="Output format (default: png)")
    parser_extract.add_argument("--shape", default="rectangle", choices=["rectangle", "circle"], help="Shape of the cards/tokens")
    parser_extract.add_argument("--threshold-lab", type=int, default=12, help="Threshold to detect colors (default: 12)")
    parser_extract.add_argument("--threshold-gray", type=int, default=70, help="Threshold to detect non-white pixels (default: 70)")
    parser_extract.add_argument("--min-area", type=float, default=0.02, help="Minimum card/token size as a fraction of the scan area (default: 0.02)")
    parser_extract.add_argument("--rows", type=int, default=6, help="Rows of cards/tokens. This is only used for sorting the extracted cards/tokens (default: 6)")
    parser_extract.add_argument("--shrink", type=int, default=10, help="Pixels to trim from every side (default: 10)")
    parser_extract.add_argument("--portrait", action="store_true", help="Rotate all cards/tokens to portrait (90 degree clockwise)")
    parser_extract.add_argument("--portrait-cc", action="store_true", help="Rotate all cards/tokens to portrait (90 degree counterclockwise)")
    parser_extract.add_argument("--rotate", action="store_true", help="Rotates the extracted cards/tokens 180 degrees")
    parser_extract.add_argument("--debug", action="store_true", help="Save debug images to help you adjust the option values")

    # scale command
    parser_scale = subparsers.add_parser("resize", help="Resizes every card/token to a fixed size.")
    parser_scale.add_argument("input", type=Path, help="Folder with cards/tokens (or a single card/token)")
    parser_scale.add_argument("output", type=Path, help="Output folder for the scaled cards/tokens")
    parser_scale.add_argument("--format", default="png", choices=["jpg", "jpeg", "png"], help="Output format (default: png)")
    parser_scale.add_argument("--width", type=int, default=970, help="Final width in pixels after scaling (default: 970)")
    height_group = parser_scale.add_mutually_exclusive_group()
    height_group.add_argument("--height", type=int, help="Final height in pixels after scaling")
    height_group.add_argument("--ratio", choices=ASPECT_RATIOS, default="poker", help="Aspect ratio of the extracted cards/tokens (default: poker)")
    parser_scale.add_argument("--interpolation", choices=INTERPOLATIONS, default="area", help="Interpolation type for scaling (default: area)")

    # preprocess command
    parser_preprocess = subparsers.add_parser("preprocess", help="Applies a consistent overlay, alpha channel and color correction to every card/token.")
    parser_preprocess.add_argument("input", type=Path, help="Folder with cards/tokens (or a single card/token)")
    parser_preprocess.add_argument("output", type=Path, help="Output folder for the preprocessed cards/tokens")
    parser_preprocess.add_argument("--format", default="png", choices=["jpg", "jpeg", "png"], help="Output format (default: png)")
    parser_preprocess.add_argument("--overlay", type=Path, help="Image to be overlaid on every card/token")
    parser_preprocess.add_argument("--alpha-mask", type=Path, help="Monochrome mask for alpha channel of every extracted card/token (white=opaque, black=transparent)")
    parser_preprocess.add_argument("--black-correction", type=int, default=0, help="Dark pixels will be set to black (Bigger value => Stronger correction) (Good: 20) (default: 0)")
    parser_preprocess.add_argument("--interpolation", choices=INTERPOLATIONS, default="cubic", help="Interpolation type for scaling overlay and alpha mask to match card/token size (default: cubic)")

    # build deck command
    parser_build = subparsers.add_parser("build", help="Builds TTS-Deck-Files")
    parser_build.add_argument("input", type=Path, help="Folder with cards (or a single card)")
    parser_build.add_argument("output", type=Path, help="Output folder for the TTS-Deck-Files")
    parser_build.add_argument("--format", default="png", choices=["jpg", "jpeg", "png"], help="Output format (default: png)")
    parser_build.add_argument("--row-width", type=int, default=10, choices=range(2,11), metavar="[2-10]", help="The maximum number of cards in one row")
    parser_build.add_argument("--column-height", type=int, default=7, choices=range(2,8), metavar="[2-7]", help="The maximum number of cards in one column")
    parser_build.add_argument("--hidden-back", type=Path, help="Hidden card back (last card slot)")
    parser_build.add_argument("--background", type=check_rgb_values, default=(0, 0, 0), nargs=3, metavar=("R", "G", "B"), help="Background color of this card sheet (default color for hidden back, if --back isn't used)")

    args = parser.parse_args()

    # Execute commands
    if args.command == "extract":
        command_extract(args)
    elif args.command == "resize":
        command_scale(args)
    elif args.command == "preprocess":
        command_preprocess(args)
    elif args.command == "build":
        command_build(args)


if __name__ == "__main__":
    main()
