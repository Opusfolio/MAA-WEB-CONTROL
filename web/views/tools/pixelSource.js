// Only handle a user-initiated transfer inside the pixel import area.
// Keep source pixels in memory until the user explicitly requests a preview.
function wirePixelSource(root) {
  root.addEventListener("paste",event=>{
    if (!event.target.closest("[data-pixel-import]")) return;
    const file = Array.from(event.clipboardData?.files || []).find(item=>item.type.startsWith("image/"));
    if (file) {
      event.preventDefault();
      loadPixelSource(file).catch(showError);
      return;
    }
    if (event.target.id==="pixelText") return;
    const text = event.clipboardData?.getData("text/plain")?.trim();
    if (!text) return;
    event.preventDefault();
    loadPixelText(text);
  });
  root.addEventListener("dragover",event=>{
    if (event.target.closest("[data-pixel-import]")) event.preventDefault();
  });
  root.addEventListener("drop",event=>{
    if (!event.target.closest("[data-pixel-import]")) return;
    event.preventDefault();
    const file = event.dataTransfer?.files?.[0];
    if (file) loadPixelSource(file).catch(showError);
  });
}

function pixelGraphemes(value) {
  const text = String(value || "").trim().replace(/[\r\n\t]+/gu," ");
  if (!text) throw new Error("请先输入文字。");
  if (typeof Intl.Segmenter!=="function") return Array.from(text).slice(0,4);
  const segments = new Intl.Segmenter(undefined,{granularity:"grapheme"}).segment(text);
  const chars = [];
  for (const part of segments) {
    chars.push(part.segment);
    if (chars.length===4) break;
  }
  return chars;
}

function pixelTextImage(chars) {
  const canvas = document.createElement("canvas");
  canvas.width=canvas.height=24;
  const ctx = canvas.getContext("2d",{willReadFrequently:true});
  ctx.fillStyle="white";
  ctx.fillRect(0,0,24,24);
  ctx.fillStyle="black";
  const wide = chars.some(char=>/[^\x00-\x7F]/u.test(char));
  const cells = wide ? chars : [chars.join("")];
  const columns = Math.min(cells.length,2);
  const width = 24/columns, height = 24/Math.ceil(cells.length/columns);
  cells.forEach((text,index)=>{
    // Center the actual ink rather than the font's nominal line box.
    const family = wide ? '"SimSun","Songti SC",serif' : "Arial,sans-serif";
    let size = wide ? Math.min(width,height) : 48;
    for (;size>0;size--) {
      ctx.font=`${size}px ${family}`;
      const m = ctx.measureText(text);
      if (m.actualBoundingBoxLeft+m.actualBoundingBoxRight>width ||
          m.actualBoundingBoxAscent+m.actualBoundingBoxDescent>height) continue;
      const x = (index%columns+.5)*width+(m.actualBoundingBoxLeft-m.actualBoundingBoxRight)/2;
      const y = (Math.floor(index/columns)+.5)*height+(m.actualBoundingBoxAscent-m.actualBoundingBoxDescent)/2;
      ctx.fillText(text,Math.round(x),Math.round(y));
      break;
    }
  });
  const pixels=ctx.getImageData(0,0,24,24);
  let ink=false;
  for (let i=0;i<pixels.data.length;i+=4) {
    const v = (pixels.data[i]+pixels.data[i+1]+pixels.data[i+2])/3 < 160 ? 0 : 255;
    pixels.data[i]=pixels.data[i+1]=pixels.data[i+2]=v;
    if (!v) ink=true;
  }
  if (!ink) throw new Error("没有可见的文字笔画，请改用其他文字。");
  ctx.putImageData(pixels,0,0);
  return canvas.toDataURL("image/png");
}

function editPixelText(input) {
  // Keep keyboard focus while revoking an older preview or pending file read.
  PIXEL_STATE.sourceVersion++;
  PIXEL_STATE.generation++;
  Object.assign(PIXEL_STATE,{text:input.value,image:"",preview:"",groups:null});
  const container = input.closest(".toolsScroll");
  container.querySelector("[data-pixel-source-status]").textContent = input.value ? "请点击生成字图。" : "尚未载入素材";
  container.querySelector("[data-pixel-preview]")?.remove();
  container.querySelector("[data-pixel-convert]").disabled = true;
  container.querySelector('[data-modern-tool="pixel_paint"]').disabled = true;
}

function clearPixelSource() {
  PIXEL_STATE.sourceVersion++;
  PIXEL_STATE.image="";
  PIXEL_STATE.text="";
  invalidatePixelPreview();
}

function loadPixelText(value) {
  try {
    const chars = pixelGraphemes(value);
    const image = pixelTextImage(chars);
    PIXEL_STATE.sourceVersion++;
    PIXEL_STATE.image=image;
    PIXEL_STATE.text=chars.join("");
    invalidatePixelPreview();
  } catch (error) {
    clearPixelSource();
    showError(error);
  }
}
