# app.py
# Seedream 4.0 Creative Studio (Streamlit)
# Polished UI with forms, presets, prompt builder, responsive results grid,
# favorites/history, diagnostics, and robust error handling.

import os
import json
import time
import zipfile
import requests
import streamlit as st

from io import BytesIO
from PIL import Image
from typing import Dict, List, Tuple, Optional

# ---------------------------------------------------------------------
# --- App Configuration ---
# ---------------------------------------------------------------------
st.set_page_config(
    page_title="Seedream 4.0 Studio",
    page_icon="✨",
    layout="wide"
)

# ---------------------------------------------------------------------
# --- Constants & Config ---
# ---------------------------------------------------------------------
TEXT_TO_IMAGE_URL = "https://fal.run/fal-ai/bytedance/seedream/v4/text-to-image"
IMAGE_EDIT_URL    = "https://fal.run/fal-ai/bytedance/seedream/v4/edit"

IMAGE_SIZE_OPTIONS = [
    "Square (1280×1280)",
    "Landscape 16:9 - FHD (1920×1080)",
    "Portrait 9:16 - FHD (1080×1920)",
    "Landscape 4:3 (1440×1080)",
    "Portrait 3:4 (1080×1440)",
    "Square 2K (2048×2048)",
    "Landscape WQHD (2560×1440)",
    "Portrait WQHD (1440×2560)",
    "Landscape 4K UHD (3840×2160)",
    "Portrait 4K UHD (2160×3840)",
    "Square 4K (4096×4096)",
]

IMAGE_SIZE_MAP = {
    "Square (1280×1280)": {"width": 1280, "height": 1280},
    "Landscape 16:9 - FHD (1920×1080)": {"width": 1920, "height": 1080},
    "Portrait 9:16 - FHD (1080×1920)": {"width": 1080, "height": 1920},
    "Landscape 4:3 (1440×1080)": {"width": 1440, "height": 1080},
    "Portrait 3:4 (1080×1440)": {"width": 1080, "height": 1440},
    "Square 2K (2048×2048)": {"width": 2048, "height": 2048},
    "Landscape WQHD (2560×1440)": {"width": 2560, "height": 1440},
    "Portrait WQHD (1440×2560)": {"width": 1440, "height": 2560},
    "Landscape 4K UHD (3840×2160)": {"width": 3840, "height": 2160},
    "Portrait 4K UHD (2160×3840)": {"width": 2160, "height": 3840},
    "Square 4K (4096×4096)": {"width": 4096, "height": 4096},
}

STYLE_CHIPS = [
    "cinematic", "studio lighting", "softbox", "hard rim light",
    "volumetric lighting", "hyper-detailed", "8k", "photorealistic",
    "film grain", "bokeh", "macro", "isometric", "product shot",
    "fashion editorial", "cyberpunk", "minimalist", "neon", "moody",
]

CAMERA_CHIPS = [
    "35mm", "50mm", "85mm", "telephoto", "ultra-wide",
    "f/1.8", "f/2.8", "f/8", "shallow depth of field",
]

COMPOSITION_CHIPS = [
    "rule of thirds", "centered composition", "leading lines",
    "top-down", "symmetry", "negative space"
]

NEGATIVE_CHIPS = [
    "blurry", "low-res", "watermark", "text artifacts", "extra limbs",
    "duplicate faces", "overexposed", "underexposed"
]

DEFAULT_T2I_PROMPT = (
    "A majestic lion wearing a crown, sitting on a throne in a futuristic "
    "city, cinematic lighting, 8k, hyper-detailed"
)
DEFAULT_EDIT_INSTRUCTIONS = "Change the background to a snowy mountain landscape, 4k, cinematic."
DEFAULT_EDIT_INPUT_URL = "https://storage.googleapis.com/falserverless/example_inputs/seedream4_edit_input_1.png"

SUPPORTED_MIN = 1024
SUPPORTED_MAX = 4096

# ---------------------------------------------------------------------
# --- Session State Bootstrap ---
# ---------------------------------------------------------------------
def _bootstrap_state():
    if "history" not in st.session_state:
        st.session_state.history = []  # list of {mode, timestamp, payload, result}
    if "favorites" not in st.session_state:
        st.session_state.favorites = []  # list of {url, meta}
    if "view_image_url" not in st.session_state:
        st.session_state.view_image_url = None
    if "detected_wh" not in st.session_state:
        st.session_state.detected_wh = (None, None)
    if "api_key" not in st.session_state:
        st.session_state.api_key = None
    if "t2i_last_payload" not in st.session_state:
        st.session_state.t2i_last_payload = None
    if "edit_last_payload" not in st.session_state:
        st.session_state.edit_last_payload = None

_bootstrap_state()

# ---------------------------------------------------------------------
# --- Small Utilities (toasts, status, caching) ---
# ---------------------------------------------------------------------
def toast(msg: str, kind: str = "info"):
    """Compatibility wrapper for toast-like feedback."""
    # Streamlit has st.toast in newer versions; fall back to st.info/success/warning/error.
    fn = getattr(st, "toast", None)
    if callable(fn):
        fn(msg)
    else:
        kind = kind.lower()
        if kind == "success":
            st.success(msg)
        elif kind == "warning":
            st.warning(msg)
        elif kind == "error":
            st.error(msg)
        else:
            st.info(msg)

class Status:
    """Compatibility wrapper for status panels."""
    def __init__(self, label: str = "Working…", state: str = "running"):
        self.label = label
        self.state = state
        self._ctx = getattr(st, "status", None)
        self._status_obj = None

    def __enter__(self):
        if callable(self._ctx):
            self._status_obj = self._ctx(self.label, state=self.state)
            return self._status_obj
        else:
            st.write(f"**{self.label}**")
            return self

    def update(self, label: Optional[str] = None, state: Optional[str] = None):
        if self._status_obj is not None:
            self._status_obj.update(label=label or self.label, state=state or self.state)
        else:
            if label:
                st.write(f"**{label}**")

    def __exit__(self, exc_type, exc, tb):
        if self._status_obj is not None:
            if exc:
                self._status_obj.update(label="Failed", state="error")
            else:
                self._status_obj.update(label="Done", state="complete")

# --- Caching network image bytes/dimensions ---
@st.cache_data(show_spinner=False, ttl=3600)
def get_image_bytes(url: str) -> Optional[bytes]:
    try:
        r = requests.get(url, timeout=30)
        r.raise_for_status()
        return r.content
    except Exception as e:
        print(f"get_image_bytes failed for {url}: {e}")
        return None

@st.cache_data(show_spinner=False, ttl=3600)
def get_image_resolution(url: str) -> Tuple[Optional[int], Optional[int]]:
    try:
        r = requests.get(url, stream=True, timeout=20)
        r.raise_for_status()
        img = Image.open(BytesIO(r.content))
        return img.size
    except Exception as e:
        print(f"get_image_resolution failed for {url}: {e}")
        return (None, None)

# ---------------------------------------------------------------------
# --- Network / API Helpers ---
# ---------------------------------------------------------------------
def make_api_request(url: str, payload: Dict, api_key: str, retries: int = 2, timeout: int = 300) -> Dict:
    """POSTs to Fal endpoint. Retries on transient errors."""
    headers = {
        "Authorization": f"Key {api_key}",
        "Content-Type": "application/json"
    }
    backoff = 1.0
    last_err = None

    for attempt in range(retries + 1):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.HTTPError as e:
            status = e.response.status_code if e.response is not None else "?"
            # Retry on 429/5xx
            if status in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(backoff)
                backoff *= 2
                last_err = e
                continue
            # Surface detailed error body if present
            detail = ""
            try:
                detail_json = e.response.json()
                detail = json.dumps(detail_json, indent=2)[:1500]
            except Exception:
                if e.response is not None and e.response.text:
                    detail = e.response.text[:1500]
            raise RuntimeError(f"API Request Failed: {status}\n{detail}") from e
        except Exception as e:
            last_err = e
            if attempt < retries:
                time.sleep(backoff)
                backoff *= 2
                continue
            raise

    if last_err:
        raise last_err
    return {}

def build_curl(url: str, payload: Dict, api_key: str) -> str:
    """Returns a cURL command for reproducibility (key masked)."""
    masked_key = f"{api_key[:4]}…{api_key[-4:]}" if api_key and len(api_key) > 8 else "****"
    return (
        "curl -X POST \\\n"
        f"  '{url}' \\\n"
        "  -H 'Content-Type: application/json' \\\n"
        f"  -H 'Authorization: Key {masked_key}' \\\n"
        f"  -d '{json.dumps(payload, ensure_ascii=False)}'"
    )

# ---------------------------------------------------------------------
# --- Prompt & Settings Helpers ---
# ---------------------------------------------------------------------
def compose_prompt(base: str, styles: List[str], camera: List[str], composition: List[str],
                   negative_terms: List[str], only_specified_characters: bool) -> str:
    parts = [base.strip()] if base else []
    if styles:
        parts.append(", " + ", ".join(styles))
    if camera:
        parts.append(", " + ", ".join(camera))
    if composition:
        parts.append(", " + ", ".join(composition))
    if only_specified_characters:
        parts.append(", do not introduce any extra or different characters not explicitly mentioned")
    if negative_terms:
        parts.append(f", avoid: {', '.join(negative_terms)}")
    # Clean commas/spaces
    prompt = " ".join(parts).strip()
    prompt = prompt.replace(" ,", ",").replace(",,", ",")
    return prompt

def clamp_dimension(val: int, lo: int = SUPPORTED_MIN, hi: int = SUPPORTED_MAX) -> int:
    return max(lo, min(hi, val))

def responsive_columns(n: int) -> List:
    """Return a responsive set of columns depending on n."""
    if n <= 1:
        return st.columns(1)
    elif n == 2:
        return st.columns(2)
    elif n <= 4:
        return st.columns(3)
    else:
        return st.columns(4)

def add_to_history(mode: str, payload: Dict, result: Dict):
    st.session_state.history.insert(0, {
        "mode": mode,
        "timestamp": int(time.time()),
        "payload": payload,
        "result": result
    })
    # Keep last 25
    st.session_state.history = st.session_state.history[:25]

def toggle_favorite(url: str, meta: Dict):
    existing = next((f for f in st.session_state.favorites if f.get("url") == url), None)
    if existing:
        st.session_state.favorites = [f for f in st.session_state.favorites if f.get("url") != url]
        toast("Removed from favorites ⭐", "warning")
    else:
        st.session_state.favorites.insert(0, {"url": url, "meta": meta})
        toast("Added to favorites ⭐", "success")

def is_favorite(url: str) -> bool:
    return any(f.get("url") == url for f in st.session_state.favorites)

def download_zip_button(images: List[Dict], filename: str = "seedream_images.zip"):
    """Offer a single zip download for all images in the list."""
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for i, img in enumerate(images, start=1):
            url = img.get("url")
            if not url:
                continue
            data = get_image_bytes(url)
            if data:
                # Try to use content-type from payload
                ext = "png"
                ctype = img.get("content_type", "")
                if "jpeg" in ctype or "jpg" in ctype:
                    ext = "jpg"
                elif "webp" in ctype:
                    ext = "webp"
                zf.writestr(f"seedream_{i}.{ext}", data)
    btn = st.download_button(
        label="Download all as .zip",
        data=buf.getvalue(),
        file_name=filename,
        mime="application/zip",
        use_container_width=True
    )
    return btn

# ---------------------------------------------------------------------
# --- Image Rendering ---
# ---------------------------------------------------------------------
def render_image_viewer():
    """Large 'lightbox' at the top if a viewer URL is set."""
    if st.session_state.view_image_url:
        with st.container(border=True):
            st.subheader("👀 Viewer")
            st.image(st.session_state.view_image_url, use_container_width=True)
            left, right = st.columns([1, 3])
            with left:
                if st.button("Close viewer", use_container_width=True):
                    st.session_state.view_image_url = None

def render_image_cards(images: List[Dict], meta: Dict):
    n = len(images)
    if n == 0:
        st.info("No images returned.")
        return

    cols = responsive_columns(n)
    for i, image in enumerate(images):
        url = image.get("url")
        ctype = image.get("content_type", "image/png")
        with cols[i % len(cols)]:
            with st.container(border=True):
                st.image(url, caption=f"{meta.get('title', 'Image')} {i+1}", use_container_width=True)
                with st.container():
                    c1, c2 = st.columns(2)
                    with c1:
                        if st.button("View", key=f"view_{meta.get('mode','')}_{i}", use_container_width=True):
                            st.session_state.view_image_url = url
                    with c2:
                        # Download single
                        data = get_image_bytes(url)
                        if data:
                            fname = f"seedream_{meta.get('mode','img')}_{meta.get('seed','random')}_{i+1}.png"
                            st.download_button(
                                "Download",
                                data=data,
                                file_name=fname,
                                mime=ctype,
                                use_container_width=True,
                                key=f"dl_{meta.get('mode','')}_{i}"
                            )
                        else:
                            st.write(" ")

                # Action row 2
                c3, c4 = st.columns(2)
                with c3:
                    fav = is_favorite(url)
                    label = "★ Unfavorite" if fav else "☆ Favorite"
                    if st.button(label, key=f"fav_{meta.get('mode','')}_{i}", use_container_width=True):
                        toggle_favorite(url, meta)
                with c4:
                    with st.expander("URL / Metadata"):
                        st.code(url)
                        st.caption(f"Seed: {meta.get('seed', 'N/A')} • Size: {meta.get('size_label', 'N/A')} • Type: {ctype}")

# ---------------------------------------------------------------------
# --- Sidebar ---
# ---------------------------------------------------------------------
with st.sidebar:
    st.header("✨ Seedream 4.0 Studio")
    st.caption("A creative space for generating and editing images with ByteDance Seedream 4.0 on Fal.")
    st.subheader("🔑 API Configuration")
    user_api_key = st.text_input(
        "Fal AI API Key",
        type="password",
        placeholder="Key begins with 'FAL-' …",
        help="Get your key from the Fal AI dashboard.",
    )
    if user_api_key:
        st.session_state.api_key = user_api_key
    # Secrets fallback
    if not st.session_state.api_key:
        st.session_state.api_key = st.secrets.get("FAL_KEY", os.environ.get("FAL_KEY"))

    if st.session_state.api_key:
        st.success("API key detected ✅")
    else:
        st.warning("No API key set. Enter one above to generate images.")

    st.markdown("---")

    st.subheader("⭐ Favorites")
    if st.session_state.favorites:
        for fav in st.session_state.favorites[:8]:
            with st.container(border=True):
                st.image(fav["url"], use_container_width=True)
                st.caption(f"Seed: {fav['meta'].get('seed', 'N/A')} • {fav['meta'].get('size_label','')}")
    else:
        st.caption("No favorites yet. Mark images ☆ from the results.")

    st.markdown("---")
    st.subheader("🕘 Recent History")
    if st.session_state.history:
        for h in st.session_state.history[:8]:
            mode = h.get("mode", "t2i")
            label = "Text-to-Image" if mode == "t2i" else "Edit"
            res = h.get("result", {})
            imgs = res.get("images", [])
            thumb = imgs[0]["url"] if imgs else None
            with st.container(border=True):
                if thumb:
                    st.image(thumb, use_container_width=True)
                st.caption(label)
    else:
        st.caption("No runs yet.")

# ---------------------------------------------------------------------
# --- Top-level UI ---
# ---------------------------------------------------------------------
st.title("Seedream 4.0 Creative Studio")
st.write("Generate and edit images with a clean workflow, useful presets, and a streamlined gallery.")

# Lightbox Viewer (if any)
render_image_viewer()

tab1, tab2 = st.tabs(["🎨 Text‑to‑Image", "✏️ Image Editing"])

# ---------------------------------------------------------------------
# --- TAB 1: Text-to-Image ---
# ---------------------------------------------------------------------
with tab1:
    left, right = st.columns([1.5, 1])

    with left:
        with st.form("t2i_form", clear_on_submit=False):
            st.subheader("Prompt")
            base_prompt = st.text_area(
                "Describe the image you want to create:",
                value=DEFAULT_T2I_PROMPT,
                height=140
            )

            with st.expander("🧰 Prompt Builder (optional)"):
                col_a, col_b = st.columns(2)
                with col_a:
                    styles = st.multiselect("Style & Look", options=STYLE_CHIPS, default=["cinematic", "hyper-detailed"])
                    camera = st.multiselect("Camera / Lens", options=CAMERA_CHIPS, default=["85mm", "f/2.8"])
                with col_b:
                    composition = st.multiselect("Composition", options=COMPOSITION_CHIPS, default=["centered composition"])
                    negative_terms = st.multiselect("Negative Terms", options=NEGATIVE_CHIPS, default=[])
                only_specified_characters = st.checkbox(
                    "Only use characters I explicitly mention (don’t add extra people/characters)",
                    value=True
                )

            st.markdown("—")

            st.subheader("Settings")
            size_label = st.selectbox("Image Size", options=IMAGE_SIZE_OPTIONS, index=0, help="Choose the output dimensions.")
            batches = st.slider("Batches", min_value=1, max_value=6, value=1, help="Number of separate generation jobs.")
            imgs_per_batch = st.slider("Images per batch", min_value=1, max_value=6, value=1, help="How many images within each batch.")
            seed = st.number_input("Seed (0 for random)", min_value=0, value=0, step=1)
            enable_safety = st.toggle("Enable safety checker", value=True)

            with st.expander("⚙️ Advanced JSON override"):
                st.caption("Optional: merge extra fields into request body (for power users).")
                advanced_json_text = st.text_area("JSON", value="{}", height=120)

            submitted = st.form_submit_button("🚀 Generate", use_container_width=True)

        # If submitted, compose prompt and hit API
        if submitted:
            if not st.session_state.api_key:
                st.error("Please enter a Fal AI API key in the sidebar.")
            elif not base_prompt.strip():
                st.warning("Prompt is required.")
            else:
                full_prompt = compose_prompt(
                    base=base_prompt,
                    styles=styles,
                    camera=camera,
                    composition=composition,
                    negative_terms=negative_terms,
                    only_specified_characters=only_specified_characters
                )
                image_size = IMAGE_SIZE_MAP[size_label]
                payload = {
                    "prompt": full_prompt,
                    "image_size": image_size,
                    "num_images": batches,
                    "max_images": imgs_per_batch,
                    "enable_safety_checker": enable_safety
                }
                if seed and seed > 0:
                    payload["seed"] = seed

                # Merge advanced JSON if valid
                try:
                    extra = json.loads(advanced_json_text or "{}")
                    if isinstance(extra, dict):
                        payload.update(extra)
                except Exception as e:
                    st.warning(f"Advanced JSON ignored (invalid): {e}")

                st.session_state.t2i_last_payload = payload

                meta = {
                    "mode": "t2i",
                    "size_label": size_label,
                    "seed": payload.get("seed", "random"),
                    "title": "Generated Image"
                }

                with Status("Submitting text-to-image request…") as s:
                    try:
                        result = make_api_request(TEXT_TO_IMAGE_URL, payload, st.session_state.api_key)
                        s.update(label="Images received. Rendering…", state="running")
                        images = result.get("images", [])
                        if images:
                            st.success(f"Successfully generated {len(images)} image(s).")
                            st.info(f"Seed used: **{result.get('seed', meta['seed'])}**")
                            meta["seed"] = result.get("seed", meta["seed"])

                            # Gallery
                            render_image_cards(images, meta)

                            # Zip download
                            download_zip_button(images, filename=f"seedream_t2i_{int(time.time())}.zip")

                            # Diagnostics / cURL
                            with st.expander("📎 Diagnostics & cURL"):
                                st.code(build_curl(TEXT_TO_IMAGE_URL, payload, st.session_state.api_key), language="bash")
                                st.json({"request_payload": payload, "api_response_keys": list(result.keys())})
                            add_to_history("t2i", payload, result)
                        else:
                            st.warning("The API did not return any images.")
                            with st.expander("Show API response"):
                                st.json(result)
                    except Exception as e:
                        st.error(str(e))

    with right:
        with st.container(border=True):
            st.subheader("Presets")
            preset = st.radio(
                "Quick style preset",
                ["None", "Cinematic Portrait", "Product Packshot", "Isometric UI", "Neon Cyberpunk"],
                index=0
            )
            if st.button("Apply preset", use_container_width=True):
                # Note: This only updates guidance text. For a full auto-fill you'd set session state keys
                toast("Preset applied. Tweak prompt + styles as needed.", "success")
                if preset == "Cinematic Portrait":
                    st.info("Try adding: `photorealistic, 85mm, f/2.0, soft rim light, shallow depth of field`")
                elif preset == "Product Packshot":
                    st.info("Try adding: `product shot, studio softbox, seamless white background, sharp focus`")
                elif preset == "Isometric UI":
                    st.info("Try adding: `isometric, clean lines, vector style, subtle shadows`")
                elif preset == "Neon Cyberpunk":
                    st.info("Try adding: `neon, moody, rain reflections, bokeh, cyberpunk`")
                else:
                    st.info("Preset: None")

            st.markdown("---")
            st.subheader("Reproducibility")
            if st.session_state.t2i_last_payload:
                st.caption("Copy the cURL command from the Diagnostics section after your next run.")
            else:
                st.caption("Run once to enable cURL/diagnostics.")

# ---------------------------------------------------------------------
# --- TAB 2: Image Editing ---
# ---------------------------------------------------------------------
with tab2:
    left, right = st.columns([1.5, 1])

    with left:
        with st.form("edit_form", clear_on_submit=False):
            st.subheader("Editing Instructions")
            edit_instructions = st.text_area(
                "Describe the edit(s) to apply:",
                value=DEFAULT_EDIT_INSTRUCTIONS,
                height=120
            )

            st.markdown("**Image URLs (one per line):**")
            url_text = st.text_area(
                " ",
                value=DEFAULT_EDIT_INPUT_URL,
                height=120,
                placeholder="https://… one per line"
            )
            image_urls_list = [u.strip() for u in url_text.strip().splitlines() if u.strip()]

            st.markdown("—")

            st.subheader("Upscaling & Output Size")
            upscale_factor = st.radio("Upscale Factor", ["2× (Default)", "4×"], horizontal=True, index=0)
            scale = 4 if "4×" in upscale_factor else 2

            # Detect size button (uses first URL)
            c1, c2 = st.columns([1, 1])
            with c1:
                detect_clicked = st.form_submit_button("🔎 Detect size from first image", use_container_width=True)
            with c2:
                reset_detect = st.form_submit_button("Reset detected size", use_container_width=True)

            detected_w, detected_h = st.session_state.detected_wh
            if reset_detect:
                st.session_state.detected_wh = (None, None)
                detected_w, detected_h = (None, None)

            if detect_clicked:
                if image_urls_list:
                    dw, dh = get_image_resolution(image_urls_list[0])
                    st.session_state.detected_wh = (dw, dh)
                    detected_w, detected_h = (dw, dh)
                    if dw and dh:
                        toast(f"Detected input: {dw}×{dh}", "success")
                    else:
                        toast("Could not detect image size (check URL).", "warning")
                else:
                    toast("Provide at least one image URL to detect size.", "warning")

            if detected_w and detected_h:
                target_w, target_h = detected_w * scale, detected_h * scale
                output_w = clamp_dimension(target_w)
                output_h = clamp_dimension(target_h)
                st.info(f"Detected input: `{detected_w} × {detected_h}`")
                st.success(f"Calculated output: `{output_w} × {output_h}`")
                if (output_w != target_w) or (output_h != target_h):
                    st.warning("Output clamped to model supported range (1024px–4096px).")
            else:
                st.info("Awaiting a valid image URL for auto-sizing… Using default 1920×1080.")
                output_w, output_h = 1920, 1080

            st.markdown("—")

            st.subheader("Generation Settings")
            edit_batches = st.slider("Batches", 1, 6, 1)
            edit_imgs_per_batch = st.slider("Images per batch", 1, 6, 1)
            edit_seed = st.number_input("Seed (0 for random)", min_value=0, value=0, step=1)
            edit_safety = st.toggle("Enable safety checker", value=True)

            with st.expander("⚙️ Advanced JSON override"):
                st.caption("Optional: merge extra fields into request body (for power users).")
                edit_advanced_json_text = st.text_area("JSON", value="{}", height=100, key="edit_adv_json")

            # Submit buttons
            edit_submitted = st.form_submit_button("🎨 Apply Edits", use_container_width=True)

        if edit_submitted:
            if not st.session_state.api_key:
                st.error("Please enter a Fal AI API key in the sidebar.")
            elif not edit_instructions.strip():
                st.warning("Editing instructions are required.")
            elif not image_urls_list:
                st.warning("Provide at least one image URL.")
            else:
                image_size = {"width": int(output_w), "height": int(output_h)}
                payload = {
                    "prompt": edit_instructions.strip(),
                    "image_urls": image_urls_list,
                    "image_size": image_size,
                    "num_images": edit_batches,
                    "max_images": edit_imgs_per_batch,
                    "enable_safety_checker": edit_safety
                }
                if edit_seed and edit_seed > 0:
                    payload["seed"] = edit_seed

                # Merge advanced JSON if valid
                try:
                    extra = json.loads(edit_advanced_json_text or "{}")
                    if isinstance(extra, dict):
                        payload.update(extra)
                except Exception as e:
                    st.warning(f"Advanced JSON ignored (invalid): {e}")

                st.session_state.edit_last_payload = payload

                meta = {
                    "mode": "edit",
                    "size_label": f"{image_size['width']}×{image_size['height']}",
                    "seed": payload.get("seed", "random"),
                    "title": "Edited Image"
                }

                # Input preview
                st.subheader("Input Preview")
                with st.container(border=True):
                    cols = responsive_columns(len(image_urls_list))
                    for i, url in enumerate(image_urls_list):
                        with cols[i % len(cols)]:
                            st.image(url, use_container_width=True)

                with Status("Submitting edit request…") as s:
                    try:
                        result = make_api_request(IMAGE_EDIT_URL, payload, st.session_state.api_key)
                        s.update(label="Images received. Rendering…", state="running")
                        images = result.get("images", [])
                        st.markdown("---")
                        st.subheader("Results")

                        if images:
                            st.success(f"Successfully edited and generated {len(images)} image(s).")
                            st.info(f"Seed used: **{result.get('seed', meta['seed'])}**")
                            meta["seed"] = result.get("seed", meta["seed"])

                            render_image_cards(images, meta)
                            download_zip_button(images, filename=f"seedream_edit_{int(time.time())}.zip")

                            with st.expander("📎 Diagnostics & cURL"):
                                st.code(build_curl(IMAGE_EDIT_URL, payload, st.session_state.api_key), language="bash")
                                st.json({"request_payload": payload, "api_response_keys": list(result.keys())})
                            add_to_history("edit", payload, result)
                        else:
                            st.warning("The API did not return any edited images.")
                            with st.expander("Show API response"):
                                st.json(result)
                    except Exception as e:
                        st.error(str(e))

    with right:
        with st.container(border=True):
            st.subheader("Tips for Better Edits")
            st.markdown(
                "- Keep instructions concise (what to change, where, style).\n"
                "- Use clear subjects: *'Replace background with snow-capped mountains, soft dusk light.'*\n"
                "- If composition matters, mention it (e.g., *'preserve subject pose and framing'*)."
            )
            st.markdown("---")
            st.subheader("Reproducibility")
            if st.session_state.edit_last_payload:
                st.caption("Copy the cURL command from the Diagnostics section after your next run.")
            else:
                st.caption("Run once to enable cURL/diagnostics.")

# ---------------------------------------------------------------------
# --- Footer / About ---
# ---------------------------------------------------------------------
st.markdown("---")
st.caption("Made with ❤️ by the community • Not affiliated with ByteDance or Fal. Use responsibly and respect content policies.")
