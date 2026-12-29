// Preview framing locally using the same post-trim bounds and fit as the converter.
// A manual conversion is still required to review the final palette and enable drawing.
function renderPixelFrame() {
  return `<details class="pixelFrame" data-pixel-frame>
    <summary>调整取景 · <span data-frame-scale></span></summary>
    <p>放大后可拖动原图或按方向键平移。这里显示取景范围，调整后请重新转换并确认色板预览。</p>
    <canvas width="288" height="288" tabindex="0" aria-label="取景原图，可用加减键缩放，方向键移动"></canvas>
    <div class="buttonRow">
      <button type="button" data-frame-step="out">缩小</button>
      <button type="button" data-frame-step="in">放大</button>
      <button type="button" data-frame-step="reset">重置取景</button>
    </div>
    <p data-frame-hint role="status"></p>
  </details>`;
}

function pixelFrameView([x,y,size],factor,dx=0,dy=0) {
  const next=Math.max(.05,Math.min(1,size*factor));
  const bound=v=>Math.max(0,Math.min(1-next,v+(size-next)/2));
  return [bound(x+dx*size),bound(y+dy*size),next];
}

function wirePixelFrame(panel,open) {
  const canvas=panel.querySelector("canvas"), hint=panel.querySelector("[data-frame-hint]");
  const source=PIXEL_STATE.image, bounds=PIXEL_STATE.frameBounds, version=PIXEL_STATE.sourceVersion;
  const [left,top,right,bottom]=bounds;
  const w=right-left, h=bottom-top;
  let drag=null, photo=null;
  const live=()=>panel.isConnected && version===PIXEL_STATE.sourceVersion && PIXEL_STATE.frameBounds===bounds;

  function draw() {
    if (!live()) return;
    const [x,y,size]=PIXEL_STATE.view;
    panel.querySelector("[data-frame-scale]").textContent=`${Math.round(100/size)}%`;
    if (!photo?.naturalWidth) return;
    const fit=PIXEL_STATE.fit;
    const side=fit==="cover" ? Math.min(w,h) : Math.max(w,h);
    const width=(fit==="stretch" ? w : side)*size;
    const height=(fit==="stretch" ? h : side)*size;
    const ctx=canvas.getContext("2d");
    ctx.fillStyle="white";
    ctx.fillRect(0,0,canvas.width,canvas.height);
    ctx.drawImage(photo,left,top,w,h,
      canvas.width*(.5-(x+size/2)*w/width),canvas.height*(.5-(y+size/2)*h/height),
      canvas.width*w/width,canvas.height*h/height);
  }
  function load() {
    if (!live() || !panel.open || photo) return;
    photo=new Image();
    photo.onload=draw;
    photo.onerror=()=>{ if (live()) hint.textContent="浏览器无法显示原图，请重新选择图片。"; };
    photo.src=source;
  }
  function change(view) {
    if (!live() || view.every((v,i)=>v===PIXEL_STATE.view[i])) return;
    PIXEL_STATE.view=view;
    discardPixelResult(panel.closest(".toolsScroll"));
    hint.textContent="取景已变化，请重新转换并预览。";
    draw();
  }
  function step(action) {
    if (action==="reset") change([0,0,1]);
    else change(pixelFrameView(PIXEL_STATE.view,action==="in" ? .9 : 1/.9));
  }
  panel.querySelectorAll("[data-frame-step]").forEach(button=>{
    button.addEventListener("click",()=>step(button.dataset.frameStep));
  });
  canvas.addEventListener("wheel",event=>{
    if (event.ctrlKey || event.metaKey || !event.deltaY) return;
    event.preventDefault();
    step(event.deltaY<0 ? "in" : "out");
  },{passive:false});
  canvas.addEventListener("keydown",event=>{
    if (event.ctrlKey || event.altKey || event.metaKey) return;
    const move={ArrowLeft:[-.1,0],ArrowRight:[.1,0],ArrowUp:[0,-.1],ArrowDown:[0,.1]};
    if (Object.hasOwn(move,event.key)) change(pixelFrameView(PIXEL_STATE.view,1,...move[event.key]));
    else if (["+", "=", "-", "Home"].includes(event.key)) step(event.key==="Home" ? "reset" : event.key==="-" ? "out" : "in");
    else return;
    event.preventDefault();
  });
  canvas.addEventListener("pointerdown",event=>{
    if (!event.isPrimary || event.button!==0 || PIXEL_STATE.view[2]===1) return;
    canvas.setPointerCapture(event.pointerId);
    drag={id:event.pointerId,x:event.clientX,y:event.clientY,view:PIXEL_STATE.view};
  });
  canvas.addEventListener("pointermove",event=>{
    if (drag?.id!==event.pointerId) return;
    const rect=canvas.getBoundingClientRect();
    if (rect.width && rect.height) change(pixelFrameView(drag.view,1,(drag.x-event.clientX)/rect.width,(drag.y-event.clientY)/rect.height));
  });
  canvas.addEventListener("lostpointercapture",()=>{drag=null;});
  panel.addEventListener("toggle",load);
  panel.open=open;
  draw();
  load();
}
