# app.py
# Seedream 4.0 Creative Studio — Image Edit auto-upload to Cloudinary
# - Enter Cloudinary creds (or set st.secrets)
# - Edit results auto-upload to Cloudinary if toggle is on

import os
import json
import time
import zipfile
import requests
import streamlit as st

from io import BytesIO
from PIL import Image
from typing import Dict, List, Tuple, Optional

# Cloudinary (required for this feature)
try:
    import cloudinary
    from cloudinary import uploader as cl_uploader
    CLOUDINARY_AVAILABLE = True
except Exception:
    CLOUDINARY_AVAILABLE = False

# ---------------- App config ----------------
st.set_page_config(page_title="Seedream 4.0 Studio", page_icon="✨", layout="wide")

# ---------------- Constants -----------------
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

STYLE_CHIPS = ["cinematic", "studio lighting", "softbox", "volumetric lighting", "hyper-detailed", "8k", "photorealistic"]
CAMERA_CHIPS = ["35mm", "50mm", "85mm", "f/1.8", "f/2.8", "telephoto", "ultra-wide"]
COMPOSITION_CHIPS = ["rule of thirds", "centered composition", "leading lines", "negative space"]
NEGATIVE_CHIPS = ["blurry", "low-res", "watermark", "text artifacts", "extra limbs", "duplicate faces"]

DEFAULT_T2I_PROMPT = "A majestic lion wearing a crown, sitting on a throne in a futuristic city, cinematic lighting, 8k, hyper-detailed"
DEFAULT_EDIT_INSTRUCTIONS = "Change the background to a snowy mountain landscape, 4k, cinematic."
DEFAULT_EDIT_INPUT_URL = "https://storage.googleapis.com/falserverless/example_inputs/seedream4_edit_input_1.png"

SUPPORTED_MIN = 1024
SUPPORTED_MAX = 4096

# ---------------- Session state -------------
def _boot():
    ss = st.session_state
    ss.setdefault("history", [])
    ss.setdefault("favorites", [])
    ss.setdefault("view_image_url", None)
    ss.setdefault("detected_wh", (None, None))
    ss.setdefault("api_key", None)
    ss.setdefault("t2i_last_payload", None)
    ss.setdefault("edit_last_payload", None)
    # Cloudinary config
    ss.setdefault("cl_auto_upload", False)
    ss.setdefault("cl_folder", "")
    ss.setdefault("cl_public_id_prefix", "")
    # try secrets/env
    ss.setdefault("CLOUDINARY_CLOUD_NAME", st.secrets.get("CLOUDINARY_CLOUD_NAME", os.getenv("CLOUDINARY_CLOUD_NAME", "")))
    ss.setdefault("CLOUDINARY_API_KEY", st.secrets.get("CLOUDINARY_API_KEY", os.getenv("CLOUDINARY_API_KEY", "")))
    ss.setdefault("CLOUDINARY_API_SECRET", st.secrets.get("CLOUDINARY_API_SECRET", os.getenv("CLOUDINARY_API_SECRET", "")))
    # if creds present -> default auto upload ON
    if ss["CLOUDINARY_CLOUD_NAME"] and (ss["CLOUDINARY_API_KEY"] and ss["CLOUDINARY_API_SECRET"]):
        ss["cl_auto_upload"] = True
_boot()

# ---------------- Utilities ----------------
def toast(msg, kind="info"):
    fn = getattr(st, "toast", None)
    if callable(fn): fn(msg)
    else:
        {"success": st.success, "warning": st.warning, "error": st.error}.get(kind, st.info)(msg)

class Status:
    def __init__(self, label="Working…", state="running"):
        self.label, self.state = label, state
        self._ctx = getattr(st, "status", None)
        self._obj = None
    def __enter__(self):
        if callable(self._ctx):
            self._obj = self._ctx(self.label, state=self.state); return self._obj
        st.write(f"**{self.label}**"); return self
    def update(self, label=None, state=None):
        if self._obj is not None: self._obj.update(label=label or self.label, state=state or self.state)
        elif label: st.write(f"**{label}**")
    def __exit__(self, et, ev, tb):
        if self._obj is not None:
            self._obj.update(label="Done" if not ev else "Failed", state="complete" if not ev else "error")

@st.cache_data(show_spinner=False, ttl=3600)
def get_image_bytes(url: str) -> Optional[bytes]:
    try:
        r = requests.get(url, timeout=30); r.raise_for_status(); return r.content
    except Exception:
        return None

@st.cache_data(show_spinner=False, ttl=3600)
def get_image_resolution(url: str) -> Tuple[Optional[int], Optional[int]]:
    try:
        r = requests.get(url, stream=True, timeout=20); r.raise_for_status()
        img = Image.open(BytesIO(r.content)); return img.size
    except Exception:
        return (None, None)

def make_api_request(url: str, payload: Dict, api_key: str, retries: int = 2, timeout: int = 300) -> Dict:
    headers = {"Authorization": f"Key {api_key}", "Content-Type": "application/json"}
    backoff = 1.0
    for attempt in range(retries + 1):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
            resp.raise_for_status(); return resp.json()
        except requests.exceptions.HTTPError as e:
            code = e.response.status_code if e.response else "?"
            if code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(backoff); backoff *= 2; continue
            try: detail = e.response.json()
            except Exception: detail = {"text": (e.response.text[:500] if e.response else str(e))}
            raise RuntimeError(f"API Request Failed: {code}\n{json.dumps(detail)[:1200]}")
        except Exception as e:
            if attempt < retries:
                time.sleep(backoff); backoff *= 2; continue
            raise

def build_curl(url: str, payload: Dict, api_key: str) -> str:
    mk = f"{api_key[:4]}…{api_key[-4:]}" if api_key and len(api_key) > 8 else "****"
    return ("curl -X POST \\\n"
            f"  '{url}' \\\n"
            "  -H 'Content-Type: application/json' \\\n"
            f"  -H 'Authorization: Key {mk}' \\\n"
            f"  -d '{json.dumps(payload, ensure_ascii=False)}'")

def compose_prompt(base, styles, camera, composition, negative_terms, only_specified_characters):
    parts = [base.strip()] if base else []
    if styles: parts.append(", " + ", ".join(styles))
    if camera: parts.append(", " + ", ".join(camera))
    if composition: parts.append(", " + ", ".join(composition))
    if only_specified_characters:
        parts.append(", do not introduce any extra or different characters not explicitly mentioned")
    if negative_terms: parts.append(f", avoid: {', '.join(negative_terms)}")
    return " ".join(parts).strip().replace(" ,", ",").replace(",,", ",")

def clamp_dimension(v, lo=SUPPORTED_MIN, hi=SUPPORTED_MAX): return max(lo, min(hi, v))
def responsive_columns(n): return st.columns(1 if n<=1 else 2 if n==2 else 3 if n<=4 else 4)
def add_to_history(mode, payload, result):
    st.session_state.history.insert(0, {"mode": mode, "timestamp": int(time.time()), "payload": payload, "result": result})
    st.session_state.history = st.session_state.history[:25]

# -------------- Cloudinary helpers --------------
def cloudinary_ready() -> bool:
    if not CLOUDINARY_AVAILABLE: return False
    name = st.session_state.get("CLOUDINARY_CLOUD_NAME")
    key  = st.session_state.get("CLOUDINARY_API_KEY")
    sec  = st.session_state.get("CLOUDINARY_API_SECRET")
    if name and key and sec:
        cloudinary.config(cloud_name=name, api_key=key, api_secret=sec, secure=True)
        return True
    return False

def cl_upload_url(url: str, folder: str = "", public_id: Optional[str] = None) -> Dict:
    params = {"folder": folder} if folder else {}
    if public_id: params["public_id"] = public_id
    return cl_uploader.upload(url, **params)

def auto_upload_images_to_cloudinary(images: List[Dict], meta: Dict) -> List[Dict]:
    """Uploads all image URLs to Cloudinary. Returns list of minimal responses."""
    if not images: return []
    if not cloudinary_ready():
        st.warning("Cloudinary not configured; skipping auto-upload.")
        return []

    out = []
    folder = st.session_state.get("cl_folder", "").strip()
    prefix = st.session_state.get("cl_public_id_prefix", "").strip()
    for idx, img in enumerate(images, start=1):
        url = img.get("url")
        if not url: continue
        public_id = f"{prefix}seedream_{meta.get('mode','img')}_{meta.get('seed','rand')}_{idx}".strip("_")
        try:
            resp = cl_upload_url(url, folder=folder, public_id=public_id)
            out.append({
                "public_id": resp.get("public_id"),
                "secure_url": resp.get("secure_url"),
                "format": resp.get("format"),
                "resource_type": resp.get("resource_type"),
                "version": resp.get("version"),
            })
        except Exception as e:
            out.append({"error": str(e), "source_url": url})
    return out

# ---------------- Sidebar ----------------
with st.sidebar:
    st.header("✨ Seedream 4.0 Studio")
    st.caption("Fal + Seedream 4.0. Edits auto-upload to Cloudinary when enabled.")
    st.subheader("🔑 Fal API Key")
    user_api_key = st.text_input("Fal AI API Key", type="password", placeholder="FAL-…")
    if user_api_key: st.session_state.api_key = user_api_key
    if not st.session_state.api_key:
        st.session_state.api_key = st.secrets.get("FAL_KEY", os.getenv("FAL_KEY"))
    st.success("Fal key detected ✅") if st.session_state.api_key else st.warning("Enter Fal key to run.")

    st.markdown("---")
    st.subheader("☁️ Cloudinary (saved once)")
    if not CLOUDINARY_AVAILABLE:
        st.error("Install Cloudinary: `pip install cloudinary`")
    st.session_state.CLOUDINARY_CLOUD_NAME = st.text_input("cloud_name", value=st.session_state.CLOUDINARY_CLOUD_NAME)
    st.session_state.CLOUDINARY_API_KEY = st.text_input("api_key", value=st.session_state.CLOUDINARY_API_KEY, type="password")
    st.session_state.CLOUDINARY_API_SECRET = st.text_input("api_secret", value=st.session_state.CLOUDINARY_API_SECRET, type="password")
    st.text_input("Folder (optional)", key="cl_folder", placeholder="e.g., seedream/edits")
    st.text_input("Public ID prefix (optional)", key="cl_public_id_prefix", placeholder="e.g., projA_")

    if cloudinary_ready():
        st.success("Cloudinary ready ✅")
        st.session_state.cl_auto_upload = st.toggle("Auto-upload to Cloudinary", value=st.session_state.cl_auto_upload)
    else:
        st.warning("Enter Cloudinary creds to enable auto-upload.")

    st.markdown("---")
    st.subheader("🕘 Recent History")
    if st.session_state.history:
        for h in st.session_state.history[:6]:
            mode = h.get("mode", "t2i")
            label = "Text-to-Image" if mode == "t2i" else "Edit"
            res = h.get("result", {})
            imgs = res.get("images", [])
            thumb = imgs[0]["url"] if imgs else None
            with st.container(border=True):
                if thumb: st.image(thumb, use_container_width=True)
                st.caption(label)
    else:
        st.caption("No runs yet.")

# ---------------- Main -------------------
st.title("Seedream 4.0 Creative Studio")

tab1, tab2 = st.tabs(["🎨 Text-to-Image", "✏️ Image Editing"])

# ---- TAB 1: Text-to-Image (unchanged basic flow) ----
with tab1:
    left, right = st.columns([1.5, 1])
    with left:
        with st.form("t2i_form"):
            st.subheader("Prompt")
            base_prompt = st.text_area("Describe the image you want to create:", value=DEFAULT_T2I_PROMPT, height=130)
            with st.expander("🧰 Prompt Builder"):
                c1, c2 = st.columns(2)
                with c1:
                    styles = st.multiselect("Style & Look", STYLE_CHIPS, default=["cinematic", "hyper-detailed"])
                    camera = st.multiselect("Camera / Lens", CAMERA_CHIPS, default=["85mm", "f/2.8"])
                with c2:
                    composition = st.multiselect("Composition", COMPOSITION_CHIPS, default=["centered composition"])
                    negative_terms = st.multiselect("Negative Terms", NEGATIVE_CHIPS, default=[])
                only_chars = st.checkbox("Only use characters I explicitly mention", value=True)
            st.subheader("Settings")
            size_label = st.selectbox("Image Size", IMAGE_SIZE_OPTIONS, index=0)
            batches = st.slider("Batches", 1, 6, 1)
            imgs_per_batch = st.slider("Images per batch", 1, 6, 1)
            seed = st.number_input("Seed (0 for random)", min_value=0, value=0, step=1)
            enable_safety = st.toggle("Enable safety checker", value=True)
            adv_text = st.text_area("⚙️ Advanced JSON (optional)", value="{}", height=80)
            go = st.form_submit_button("🚀 Generate", use_container_width=True)

        if go:
            if not st.session_state.api_key:
                st.error("Please enter your Fal API key.")
            elif not base_prompt.strip():
                st.warning("Prompt is required.")
            else:
                full_prompt = compose_prompt(base_prompt, styles, camera, composition, negative_terms, only_chars)
                payload = {
                    "prompt": full_prompt,
                    "image_size": IMAGE_SIZE_MAP[size_label],
                    "num_images": batches,
                    "max_images": imgs_per_batch,
                    "enable_safety_checker": enable_safety,
                }
                if seed > 0: payload["seed"] = seed
                try:
                    extra = json.loads(adv_text or "{}")
                    if isinstance(extra, dict): payload.update(extra)
                except Exception as e:
                    st.warning(f"Ignoring advanced JSON: {e}")

                with Status("Submitting text-to-image request…"):
                    try:
                        result = make_api_request(TEXT_TO_IMAGE_URL, payload, st.session_state.api_key)
                        images = result.get("images", [])
                        if images:
                            st.success(f"Generated {len(images)} image(s). Seed: {result.get('seed','random')}")
                            cols = responsive_columns(len(images))
                            for i, img in enumerate(images):
                                with cols[i % len(cols)]:
                                    st.image(img["url"], caption=f"Image {i+1}", use_container_width=True)
                            add_to_history("t2i", payload, result)
                        else:
                            st.warning("API returned no images.")
                            with st.expander("API response"): st.json(result)
                    except Exception as e:
                        st.error(str(e))

    with right:
        st.info("Tip: Use the Prompt Builder to add lighting, lens, and composition quickly.")

# ---- TAB 2: Image Editing (auto-upload to Cloudinary) ----
with tab2:
    left, right = st.columns([1.5, 1])

    with left:
        with st.form("edit_form"):
            st.subheader("Editing Instructions")
            edit_instructions = st.text_area("Describe the edit(s) to apply:", value=DEFAULT_EDIT_INSTRUCTIONS, height=110)

            st.markdown("**Image URLs (one per line):**")
            url_text = st.text_area(" ", value=DEFAULT_EDIT_INPUT_URL, height=110, placeholder="https://… one per line")
            image_urls_list = [u.strip() for u in url_text.strip().splitlines() if u.strip()]

            st.subheader("Upscaling & Output Size")
            upscale = st.radio("Upscale Factor", ["2× (Default)", "4×"], horizontal=True, index=0)
            scale = 4 if "4×" in upscale else 2

            c1, c2 = st.columns(2)
            with c1:
                detect = st.form_submit_button("🔎 Detect size from first image", use_container_width=True)
            with c2:
                reset_det = st.form_submit_button("Reset detected size", use_container_width=True)

            dw, dh = st.session_state.detected_wh
            if reset_det:
                st.session_state.detected_wh = (None, None); dw, dh = (None, None)
            if detect:
                if image_urls_list:
                    w, h = get_image_resolution(image_urls_list[0]); st.session_state.detected_wh = (w, h); dw, dh = (w, h)
                    toast(f"Detected {w}×{h}" if (w and h) else "Could not detect image size.", "success" if (w and h) else "warning")
                else:
                    toast("Provide at least one image URL.", "warning")

            if dw and dh:
                tw, th = dw*scale, dh*scale
                out_w, out_h = clamp_dimension(tw), clamp_dimension(th)
                st.info(f"Detected input: `{dw} × {dh}`"); st.success(f"Calculated output: `{out_w} × {out_h}`")
                if (out_w, out_h) != (tw, th): st.warning("Clamped to 1024–4096.")
            else:
                st.info("Defaulting to 1920×1080 until a size is detected.")
                out_w, out_h = 1920, 1080

            st.subheader("Generation Settings")
            eb = st.slider("Batches", 1, 6, 1)
            ei = st.slider("Images per batch", 1, 6, 1)
            eseed = st.number_input("Seed (0 for random)", 0, step=1)
            esafe = st.toggle("Enable safety checker", value=True)
            eadv = st.text_area("⚙️ Advanced JSON (optional)", value="{}", height=70)

            run_edit = st.form_submit_button("🎨 Apply Edits", use_container_width=True)

        if run_edit:
            if not st.session_state.api_key:
                st.error("Please enter your Fal API key.")
            elif not edit_instructions.strip():
                st.warning("Editing instructions are required.")
            elif not image_urls_list:
                st.warning("Provide at least one image URL.")
            else:
                payload = {
                    "prompt": edit_instructions.strip(),
                    "image_urls": image_urls_list,
                    "image_size": {"width": int(out_w), "height": int(out_h)},
                    "num_images": eb,
                    "max_images": ei,
                    "enable_safety_checker": esafe
                }
                if eseed > 0: payload["seed"] = eseed
                try:
                    extra = json.loads(eadv or "{}")
                    if isinstance(extra, dict): payload.update(extra)
                except Exception as e:
                    st.warning(f"Ignoring advanced JSON: {e}")

                st.subheader("Input Preview")
                with st.container(border=True):
                    cols = responsive_columns(len(image_urls_list))
                    for i, u in enumerate(image_urls_list):
                        with cols[i % len(cols)]:
                            st.image(u, use_container_width=True)

                with Status("Submitting edit request…"):
                    try:
                        result = make_api_request(IMAGE_EDIT_URL, payload, st.session_state.api_key)
                        images = result.get("images", [])
                        st.markdown("---"); st.subheader("Results")
                        if images:
                            st.success(f"Edited {len(images)} image(s). Seed: {result.get('seed','random')}")
                            # show images
                            cols = responsive_columns(len(images))
                            for i, img in enumerate(images):
                                with cols[i % len(cols)]:
                                    st.image(img["url"], caption=f"Edited {i+1}", use_container_width=True)

                            # --- AUTO UPLOAD TO CLOUDINARY ---
                            if st.session_state.cl_auto_upload and cloudinary_ready():
                                st.markdown("### ☁️ Upload")
                                with Status("Uploading to Cloudinary…"):
                                    upload_res = auto_upload_images_to_cloudinary(images, {
                                        "mode": "edit",
                                        "seed": result.get("seed", payload.get("seed", "random"))
                                    })
                                # show compact results
                                for j, r in enumerate(upload_res, start=1):
                                    with st.container(border=True):
                                        if r.get("error"):
                                            st.error(f"{j}. Upload failed: {r['error']}")
                                        else:
                                            st.success(f"{j}. {r['public_id']}")
                                            st.write(r.get("secure_url"))
                            elif not cloudinary_ready():
                                st.info("Cloudinary not configured. Configure in sidebar to enable auto-upload.")
                            else:
                                st.info("Auto-upload is OFF (toggle in sidebar).")

                            add_to_history("edit", payload, result)
                        else:
                            st.warning("API returned no edited images.")
                            with st.expander("API response"): st.json(result)
                    except Exception as e:
                        st.error(str(e))

    with right:
        st.info("When Cloudinary creds are set and Auto-upload is ON, edited images are uploaded automatically after generation.")
        st.caption("Optional folder and public_id prefix help organize assets.")

st.markdown("---")
st.caption("Made with ❤️ by the community • Not affiliated with ByteDance, Fal, or Cloudinary.")
