import streamlit as st
import requests
import os
import json
import time
import zipfile
from io import BytesIO
from PIL import Image
from urllib.parse import urlparse
from datetime import datetime

# =========================
# App Configuration
# =========================
st.set_page_config(
    page_title="Seedream 4.0 Studio",
    page_icon="✨",
    layout="wide"
)

# =========================
# Constants
# =========================
TEXT_TO_IMAGE_URL = "https://fal.run/fal-ai/bytedance/seedream/v4/text-to-image"
IMAGE_EDIT_URL = "https://fal.run/fal-ai/bytedance/seedream/v4/edit"

RESOLUTION_OPTIONS = {
    "Square (1280x1280)": {"width": 1280, "height": 1280},
    "Landscape 16:9 - FHD (1920x1080)": {"width": 1920, "height": 1080},
    "Portrait 9:16 - FHD (1080x1920)": {"width": 1080, "height": 1920},
    "Landscape 4:3 (1440x1080)": {"width": 1440, "height": 1080},
    "Portrait 3:4 (1080x1440)": {"width": 1080, "height": 1440},
    "Square 2K (2048x2048)": {"width": 2048, "height": 2048},
    "Landscape WQHD (2560x1440)": {"width": 2560, "height": 1440},
    "Portrait WQHD (1440x2560)": {"width": 1440, "height": 2560},
    "Landscape 4K UHD (3840x2160)": {"width": 3840, "height": 2160},
    "Portrait 4K UHD (2160x3840)": {"width": 2160, "height": 3840},
    "Square 4K (4096x4096)": {"width": 4096, "height": 4096},
}

STYLE_TAGS = [
    "cinematic lighting", "volumetric light", "global illumination", "HDR",
    "8k", "hyper detailed", "dslr bokeh", "anamorphic",
    "studio soft light", "color graded", "golden hour", "sharp focus",
    "analog film", "noisy grain", "isometric", "illustration", "digital art",
    "product render", "fashion editorial", "portrait photography"
]

PROMPT_TEMPLATES = {
    "Portrait": "Ultra detailed portrait of {subject}, 85mm lens, shallow depth of field, rim light, skin texture preserved",
    "Product": "Studio product shot of {subject} on seamless background, softbox lighting, reflective surface, high contrast, crisp edges",
    "Landscape": "Epic wide shot of {subject}, dramatic clouds, atmospheric perspective, high dynamic range",
    "Architecture": "Modern {subject}, clean lines, leading lines, perspective corrected, architectural photography",
    "Concept Art": "{subject}, mood painting, dramatic composition, high detail, artstation trending"
}

# =========================
# Helpers
# =========================
def get_fal_key():
    key = st.session_state.get("FAL_KEY") or st.secrets.get("FAL_KEY") or os.environ.get("FAL_KEY")
    return key

def set_fal_key(k):
    st.session_state["FAL_KEY"] = k

def is_valid_url(url: str) -> bool:
    try:
        p = urlparse(url)
        return p.scheme in ("http", "https") and bool(p.netloc)
    except Exception:
        return False

def build_prompt(base: str, style_tags: list[str], negative: str | None) -> str:
    tags = ", ".join(style_tags) if style_tags else ""
    final = base.strip()
    if tags:
        final = f"{final}, {tags}"
    if negative and negative.strip():
        final = f"{final}\nNegative prompt: {negative.strip()}"
    return final

def clean_filename(text: str) -> str:
    keep = "".join(c if c.isalnum() or c in (" ", "_", "-") else "_" for c in text)
    return "_".join(keep.strip().split())[:64] or "seedream"

@st.cache_data(show_spinner=False, ttl=3600)
def get_image_bytes(url):
    try:
        r = requests.get(url, timeout=60)
        r.raise_for_status()
        return r.content
    except requests.exceptions.RequestException:
        return None

@st.cache_data(show_spinner=False, ttl=3600)
def get_image_resolution(url):
    try:
        r = requests.get(url, stream=True, timeout=20)
        r.raise_for_status()
        img = Image.open(BytesIO(r.content))
        return img.size
    except Exception:
        return None, None

def make_api_request(url, payload, api_key):
    headers = {
        "Authorization": f"Key {api_key}",
        "Content-Type": "application/json"
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=300)
    resp.raise_for_status()
    return resp.json()

def zip_images(images: list[dict], default_name: str = "seedream_images.zip") -> BytesIO:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for i, img in enumerate(images, 1):
            url = img.get("url")
            if not url:
                continue
            data = get_image_bytes(url)
            if not data:
                continue
            ext = "png"
            ct = img.get("content_type", "")
            if "jpeg" in ct or "jpg" in ct:
                ext = "jpg"
            fname = f"{default_name.rstrip('.zip')}_{i}.{ext}"
            zf.writestr(fname, data)
    buf.seek(0)
    return buf

def history_init():
    if "history" not in st.session_state:
        st.session_state.history = []  # list of dicts with {type, time, payload, result, seed, settings}
    if "t2i_results" not in st.session_state:
        st.session_state.t2i_results = []  # latest t2i images
    if "edit_results" not in st.session_state:
        st.session_state.edit_results = []  # latest edit images
    if "presets" not in st.session_state:
        st.session_state.presets = {}  # name -> dict
    if "seed_lock" not in st.session_state:
        st.session_state.seed_lock = False

def record_history(entry: dict):
    st.session_state.history.insert(0, entry)

def preset_save(name: str, data: dict):
    if not name:
        return
    st.session_state.presets[name] = data

def preset_load(name: str) -> dict:
    return st.session_state.presets.get(name, {})

# =========================
# Sidebar
# =========================
history_init()

with st.sidebar:
    st.header("✨ Seedream 4.0 Studio")
    st.caption("Creative studio for Bytedance Seedream 4.0")
    api_key_input = st.text_input("Fal AI API Key", value=get_fal_key() or "", type="password")
    if api_key_input:
        set_fal_key(api_key_input)
    st.toggle("Seed lock across runs", key="seed_lock", help="Keep the same seed unless you change it")
    st.toggle("Advanced mode", key="advanced_mode", help="Show more controls")

    st.markdown("---")
    st.subheader("Presets")
    colp1, colp2 = st.columns([2, 1], vertical_alignment="center")
    with colp1:
        preset_name = st.text_input("New preset name", value="", placeholder="e.g. Portrait 4k crisp")
    with colp2:
        if st.button("Save current as preset"):
            preset_data = {
                "t2i": {
                    "size": st.session_state.get("size_t2i", "Square (1280x1280)"),
                    "num_images": st.session_state.get("num_images_t2i", 1),
                    "max_images": st.session_state.get("max_images_t2i", 1),
                    "seed": st.session_state.get("seed_t2i", 0),
                    "safety": st.session_state.get("safety_t2i", False),
                    "style_tags": st.session_state.get("style_tags_t2i", []),
                },
                "edit": {
                    "upscale": st.session_state.get("upscale_factor", "2x (Default)"),
                    "num_images": st.session_state.get("num_images_edit", 1),
                    "max_images": st.session_state.get("max_images_edit", 1),
                    "seed": st.session_state.get("seed_edit", 0),
                    "safety": st.session_state.get("safety_edit", False),
                }
            }
            preset_save(preset_name.strip(), preset_data)
            st.success("Preset saved")

    if st.session_state.presets:
        chosen = st.selectbox("Load preset", options=[""] + list(st.session_state.presets.keys()))
        if chosen:
            p = preset_load(chosen)
            if "t2i" in p:
                t2i = p["t2i"]
                st.session_state.size_t2i = t2i.get("size", st.session_state.get("size_t2i", "Square (1280x1280)"))
                st.session_state.num_images_t2i = t2i.get("num_images", 1)
                st.session_state.max_images_t2i = t2i.get("max_images", 1)
                st.session_state.seed_t2i = t2i.get("seed", 0)
                st.session_state.safety_t2i = t2i.get("safety", False)
                st.session_state.style_tags_t2i = t2i.get("style_tags", [])
            if "edit" in p:
                ed = p["edit"]
                st.session_state.upscale_factor = ed.get("upscale", "2x (Default)")
                st.session_state.num_images_edit = ed.get("num_images", 1)
                st.session_state.max_images_edit = ed.get("max_images", 1)
                st.session_state.seed_edit = ed.get("seed", 0)
                st.session_state.safety_edit = ed.get("safety", False)
            st.info("Preset applied. You can tweak further in tabs below")

# =========================
# Main
# =========================
st.title("Seedream 4.0 Creative Studio")
tabs = st.tabs(["🎨 Text to Image", "✏️ Image Editing", "🕘 History"])

# =========================
# Tab 1: Text to Image
# =========================
with tabs[0]:
    with st.form("t2i_form", clear_on_submit=False):
        st.subheader("Generate Images from Text")
        c1, c2 = st.columns([2, 1])

        with c1:
            prompt_col1, prompt_col2 = st.columns([3, 2])
            with prompt_col1:
                base_prompt = st.text_area(
                    "Prompt",
                    value=st.session_state.get("prompt_t2i", "A majestic lion wearing a crown, sitting on a throne in a futuristic city"),
                    height=140,
                    key="prompt_t2i"
                )
            with prompt_col2:
                st.markdown("Templates")
                tcol1, tcol2 = st.columns(2)
                subj = st.text_input("Template subject", value="the subject")
                with tcol1:
                    temp_choice = st.selectbox("Choose template", options=[""] + list(PROMPT_TEMPLATES.keys()))
                with tcol2:
                    if st.button("Insert template"):
                        if temp_choice:
                            tpl = PROMPT_TEMPLATES[temp_choice].replace("{subject}", subj)
                            st.session_state.prompt_t2i = (st.session_state.get("prompt_t2i", "").strip() + "\n" + tpl).strip()

                st.markdown("Style tags")
                st.session_state.style_tags_t2i = st.multiselect(
                    "Select styles",
                    options=STYLE_TAGS,
                    default=st.session_state.get("style_tags_t2i", []),
                    help="Quick style descriptors to append"
                )

                neg_toggle = st.checkbox("Add negative prompt")
                negative_prompt = ""
                if neg_toggle:
                    negative_prompt = st.text_area("Negative prompt", value="low quality, blurry, deformed, watermark", height=70)

                if st.checkbox("Show composed prompt preview", value=True):
                    preview = build_prompt(st.session_state.get("prompt_t2i", ""), st.session_state.get("style_tags_t2i", []), negative_prompt if neg_toggle else "")
                    st.code(preview)

        with c2:
            st.markdown("Settings")
            image_size_option_t2i = st.selectbox("Image size", list(RESOLUTION_OPTIONS.keys()), index=list(RESOLUTION_OPTIONS.keys()).index(st.session_state.get("size_t2i", "Square (1280x1280)")), key="size_t2i")
            st.caption(f"{RESOLUTION_OPTIONS[image_size_option_t2i]['width']} × {RESOLUTION_OPTIONS[image_size_option_t2i]['height']}")

            coln = st.columns(2)
            with coln[0]:
                num_images_t2i = st.slider("Number of generations", 1, 6, st.session_state.get("num_images_t2i", 1), key="num_images_t2i")
            with coln[1]:
                max_images_t2i = st.slider("Images per generation", 1, 6, st.session_state.get("max_images_t2i", 1), key="max_images_t2i")

            seed_t2i = st.number_input("Seed (0 for random)", value=st.session_state.get("seed_t2i", 0), min_value=0, step=1, key="seed_t2i")
            safety_t2i = st.checkbox("Disable safety checker", value=st.session_state.get("safety_t2i", False), key="safety_t2i", help="Unchecked uses safety checks")

            st.markdown("---")
            st.markdown("Quick actions")
            qcol1, qcol2 = st.columns(2)
            with qcol1:
                copy_json = {
                    "prompt": st.session_state.get("prompt_t2i", ""),
                    "image_size": RESOLUTION_OPTIONS[image_size_option_t2i],
                    "num_images": num_images_t2i,
                    "max_images": max_images_t2i,
                    "seed": seed_t2i,
                    "enable_safety_checker": not safety_t2i
                }
                st.code(json.dumps(copy_json, indent=2))

            with qcol2:
                st.write("Tips")
                st.caption("Use style tags for consistent look")
                st.caption("Lock seed to reproduce a result")

        submitted_t2i = st.form_submit_button("Generate", type="primary")

    if submitted_t2i:
        api_key = get_fal_key()
        if not api_key:
            st.error("Fal AI API key missing in sidebar")
        elif not st.session_state.get("prompt_t2i", "").strip():
            st.warning("Please enter a prompt")
        else:
            final_prompt = build_prompt(st.session_state["prompt_t2i"], st.session_state.get("style_tags_t2i", []), negative_prompt if neg_toggle else "")
            payload = {
                "prompt": final_prompt,
                "image_size": RESOLUTION_OPTIONS[image_size_option_t2i],
                "num_images": num_images_t2i,
                "max_images": max_images_t2i,
                "enable_safety_checker": not safety_t2i
            }
            if st.session_state.seed_lock and st.session_state.get("last_seed_t2i"):
                payload["seed"] = st.session_state["last_seed_t2i"]
            elif seed_t2i > 0:
                payload["seed"] = seed_t2i

            with st.spinner("Generating images"):
                try:
                    t0 = time.time()
                    result = make_api_request(TEXT_TO_IMAGE_URL, payload, api_key)
                    dt = time.time() - t0
                    images = result.get("images", [])
                    used_seed = result.get("seed", payload.get("seed", 0))
                    st.session_state.last_seed_t2i = used_seed
                    st.session_state.t2i_results = images

                    record_history({
                        "type": "t2i",
                        "time": datetime.utcnow().isoformat(),
                        "payload": payload,
                        "result": {"images": images, "seed": used_seed, "latency": dt}
                    })

                    if images:
                        st.success(f"Generated {len(images)} image(s) in {dt:.1f}s  •  seed {used_seed if used_seed else 'random'}")
                        st.markdown("#### Results")
                        sel_flags = []
                        cols = st.columns(min(len(images), 4))
                        for i, img in enumerate(images):
                            col = cols[i % len(cols)]
                            with col:
                                with st.container(border=True):
                                    st.image(img["url"], use_container_width=True, caption=f"Image {i+1}")
                                    w, h = get_image_resolution(img["url"])
                                    st.caption(f"Size: {w}×{h}" if w and h else "Size unknown")
                                    c1, c2 = st.columns(2)
                                    with c1:
                                        data = get_image_bytes(img["url"])
                                        if data:
                                            st.download_button(
                                                "Download",
                                                data=data,
                                                file_name=f"seedream_{used_seed or 'random'}_{i+1}.png",
                                                mime=img.get("content_type", "image/png"),
                                                use_container_width=True
                                            )
                                    with c2:
                                        sel = st.checkbox("Select", key=f"t2i_sel_{i}")
                                        sel_flags.append(sel)
                                    if st.button("Use in Edit", key=f"use_in_edit_{i}"):
                                        prev = st.session_state.get("image_urls_text", "")
                                        st.session_state.image_urls_text = (prev + ("\n" if prev else "") + img["url"])
                                        st.success("Added to edit input list")

                        if any(sel_flags):
                            chosen = [img for img, flag in zip(images, sel_flags) if flag]
                            zbuf = zip_images(chosen, default_name=clean_filename(st.session_state.get("prompt_t2i", "seedream")) + ".zip")
                            st.download_button("Download selected as ZIP", data=zbuf, file_name="seedream_images.zip", mime="application/zip", use_container_width=True)
                    else:
                        st.warning("No images returned")
                        with st.expander("API response"):
                            st.json(result)
                except requests.exceptions.HTTPError as e:
                    st.error(f"API error: {e.response.status_code}  {e.response.text}")
                except Exception as e:
                    st.error(f"Unexpected error: {e}")

# =========================
# Tab 2: Image Editing
# =========================
with tabs[1]:
    with st.form("edit_form", clear_on_submit=False):
        st.subheader("Edit Images with Instructions")

        c1, c2 = st.columns([2, 1])

        with c1:
            prompt_edit = st.text_area(
                "Editing instructions",
                value=st.session_state.get("prompt_edit", "Change the background to a snowy mountain landscape, 4k, cinematic."),
                height=100,
                key="prompt_edit"
            )
            st.caption("Provide clear edit directives and any desired style tags")

            # Sources for image URLs
            st.markdown("Image URLs (one per line)")
            url_default = st.session_state.get("image_urls_text", "https://storage.googleapis.com/falserverless/example_inputs/seedream4_edit_input_1.png")
            image_urls_text = st.text_area(
                " ",
                value=url_default,
                height=140,
                key="image_urls_text"
            )
            image_urls_list = [u.strip() for u in image_urls_text.strip().split("\n") if u.strip()]
            # Show last T2I to add quickly
            if st.session_state.t2i_results:
                with st.expander("Add from latest Text to Image results"):
                    cols_add = st.columns(min(len(st.session_state.t2i_results), 4))
                    add_list = []
                    for i, img in enumerate(st.session_state.t2i_results):
                        col = cols_add[i % len(cols_add)]
                        with col:
                            st.image(img["url"], use_container_width=True)
                            if st.button("Add", key=f"add_edit_{i}"):
                                add_list.append(img["url"])
                    if add_list:
                        joined = image_urls_text.strip() + ("\n" if image_urls_text.strip() else "") + "\n".join(add_list)
                        st.session_state.image_urls_text = joined
                        st.rerun()

        with c2:
            st.markdown("Settings")
            upscale_factor = st.radio("Upscale factor", ["2x (Default)", "4x"], horizontal=True, key="upscale_factor")
            scale = 4 if upscale_factor == "4x" else 2

            # Detect resolution from first URL
            first_url = image_urls_list[0] if image_urls_list else None
            valid_first = is_valid_url(first_url) if first_url else False
            if valid_first:
                w, h = get_image_resolution(first_url)
            else:
                w, h = None, None

            if w and h:
                target_w, target_h = min(4096, max(1024, w * scale)), min(4096, max(1024, h * scale))
                st.info(f"Detected input {w} × {h}")
                st.success(f"Calculated output {target_w} × {target_h}")
            else:
                target_w, target_h = 1920, 1080
                st.info("Awaiting a valid image URL for auto size")

            st.session_state.output_w = target_w
            st.session_state.output_h = target_h

            coln = st.columns(2)
            with coln[0]:
                num_images_edit = st.slider("Number of generations", 1, 6, st.session_state.get("num_images_edit", 1), key="num_images_edit")
            with coln[1]:
                max_images_edit = st.slider("Images per generation", 1, 6, st.session_state.get("max_images_edit", 1), key="max_images_edit")

            seed_edit = st.number_input("Seed (0 for random)", value=st.session_state.get("seed_edit", 0), min_value=0, step=1, key="seed_edit")
            safety_edit = st.checkbox("Disable safety checker", value=st.session_state.get("safety_edit", False), key="safety_edit")

        submitted_edit = st.form_submit_button("Edit", type="primary")

    if submitted_edit:
        api_key = get_fal_key()
        if not api_key:
            st.error("Fal AI API key missing in sidebar")
        elif not prompt_edit.strip() or not image_urls_list:
            st.warning("Provide editing instructions and at least one image URL")
        elif not all(is_valid_url(u) for u in image_urls_list):
            st.error("One or more URLs are invalid")
        else:
            payload = {
                "prompt": prompt_edit.strip(),
                "image_urls": image_urls_list,
                "image_size": {"width": st.session_state.output_w, "height": st.session_state.output_h},
                "num_images": num_images_edit,
                "max_images": max_images_edit,
                "enable_safety_checker": not safety_edit
            }
            if st.session_state.seed_lock and st.session_state.get("last_seed_edit"):
                payload["seed"] = st.session_state["last_seed_edit"]
            elif seed_edit > 0:
                payload["seed"] = seed_edit

            with st.spinner("Applying edits"):
                try:
                    t0 = time.time()
                    result = make_api_request(IMAGE_EDIT_URL, payload, api_key)
                    dt = time.time() - t0
                    images = result.get("images", [])
                    used_seed = result.get("seed", payload.get("seed", 0))
                    st.session_state.last_seed_edit = used_seed
                    st.session_state.edit_results = images

                    record_history({
                        "type": "edit",
                        "time": datetime.utcnow().isoformat(),
                        "payload": payload,
                        "result": {"images": images, "seed": used_seed, "latency": dt}
                    })

                    st.subheader("Input preview")
                    in_cols = st.columns(min(len(image_urls_list), 4)) if image_urls_list else []
                    for i, url in enumerate(image_urls_list):
                        with in_cols[i % len(in_cols)]:
                            st.image(url, use_container_width=True)

                    st.markdown("---")
                    if images:
                        st.success(f"Edited and generated {len(images)} image(s) in {dt:.1f}s  •  seed {used_seed if used_seed else 'random'}")
                        out_cols = st.columns(min(len(images), 4))
                        sel_flags = []
                        for i, img in enumerate(images):
                            col = out_cols[i % len(out_cols)]
                            with col:
                                with st.container(border=True):
                                    st.image(img["url"], caption=f"Edited {i+1}", use_container_width=True)
                                    w, h = get_image_resolution(img["url"])
                                    st.caption(f"Size: {w}×{h}" if w and h else "Size unknown")
                                    c1, c2 = st.columns(2)
                                    with c1:
                                        data = get_image_bytes(img["url"])
                                        if data:
                                            st.download_button(
                                                "Download",
                                                data=data,
                                                file_name=f"seedream_edit_{used_seed or 'random'}_{i+1}.png",
                                                mime=img.get("content_type", "image/png"),
                                                use_container_width=True
                                            )
                                    with c2:
                                        sel = st.checkbox("Select", key=f"edit_sel_{i}")
                                        sel_flags.append(sel)
                        if any(sel_flags):
                            chosen = [img for img, flag in zip(images, sel_flags) if flag]
                            zbuf = zip_images(chosen, default_name="seedream_edit.zip")
                            st.download_button("Download selected as ZIP", data=zbuf, file_name="seedream_edit.zip", mime="application/zip", use_container_width=True)
                    else:
                        st.warning("No images returned")
                        with st.expander("API response"):
                            st.json(result)
                except requests.exceptions.HTTPError as e:
                    st.error(f"API error: {e.response.status_code}  {e.response.text}")
                except Exception as e:
                    st.error(f"Unexpected error: {e}")

# =========================
# Tab 3: History
# =========================
with tabs[2]:
    st.subheader("Session history")
    if not st.session_state.history:
        st.info("No history yet")
    else:
        for idx, item in enumerate(st.session_state.history):
            kind = item["type"]
            time_str = item["time"].replace("T", " ").split(".")[0] + " UTC"
            with st.expander(f"{idx+1}. {kind.upper()} at {time_str}"):
                st.markdown("**Payload**")
                st.code(json.dumps(item["payload"], indent=2))
                st.markdown("**Result summary**")
                st.json({"seed": item["result"].get("seed"), "latency_sec": round(item["result"].get("latency", 0), 2), "images_count": len(item["result"].get("images", []))})
                imgs = item["result"].get("images", [])
                if imgs:
                    gcols = st.columns(min(len(imgs), 4))
                    for i, img in enumerate(imgs):
                        with gcols[i % len(gcols)]:
                            st.image(img["url"], use_container_width=True)
                            data = get_image_bytes(img["url"])
                            if data:
                                st.download_button(
                                    "Download",
                                    data=data,
                                    file_name=f"history_{kind}_{i+1}.png",
                                    mime=img.get("content_type", "image/png"),
                                    key=f"hist_dl_{idx}_{i}"
                                )

    st.markdown("---")
    ccol1, ccol2, ccol3 = st.columns([1, 1, 2])
    with ccol1:
        if st.button("Clear history"):
            st.session_state.history = []
            st.success("History cleared")
    with ccol2:
        if st.button("Clear cached images"):
            get_image_bytes.clear()
            get_image_resolution.clear()
            st.success("Cache cleared")
    with ccol3:
        st.caption("History is kept in session only")

# =========================
# Footer
# =========================
st.markdown("---")
st.caption("Made with love by the community")

