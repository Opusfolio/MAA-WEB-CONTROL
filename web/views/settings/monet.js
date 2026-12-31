// Sample a small local copy once per wallpaper. The screen theme and opacity
// can then change independently without decoding the image again.
const MaaMonet = (() => {
  const practiceColors = {solar:"#f88e69", ridge:"#3a9285", tide:"#db5063"};
  let sample = null, status = "", activeKey = "";

  function dominant(pixels) {
    const bins = new Map();
    for (let i=0; i<pixels.length; i+=4) {
      const r=pixels[i], g=pixels[i+1], b=pixels[i+2], a=pixels[i+3];
      if (a < 128) continue;
      const key = (r>>5)*64+(g>>5)*8+(b>>5);
      const bucket = bins.get(key) || {r:0,g:0,b:0,n:0,score:0};
      bucket.r+=r; bucket.g+=g; bucket.b+=b; bucket.n++;
      bucket.score+=1+(Math.max(r,g,b)-Math.min(r,g,b))/64;
      bins.set(key,bucket);
    }
    const best = [...bins.values()].sort((a,b)=>b.score-a.score)[0];
    if (!best) return "";
    return "#" + [best.r,best.g,best.b].map(v=>Math.round(v/best.n).toString(16).padStart(2,"0")).join("");
  }

  function luminance(rgb) {
    return rgb.reduce((sum,c,i)=>{
      const v=c/255;
      return sum+[.2126,.7152,.0722][i]*(v<=.04045?v/12.92:((v+.055)/1.055)**2.4);
    },0);
  }

  function palette(seed, light, neutral, opacity) {
    if (!/^#[\da-f]{6}$/i.test(seed)) return null;
    const [r,g,b]=seed.slice(1).match(/../g).map(pair=>parseInt(pair,16)/255);
    const hi=Math.max(r,g,b), lo=Math.min(r,g,b), delta=hi-lo;
    const sector=delta===0?0:hi===r?(g-b)/delta:hi===g?2+(b-r)/delta:4+(r-g)/delta;
    const hue=Math.round((sector+6)*60)%360;
    const saturation=delta?delta/(1-Math.abs(hi+lo-1)):0;
    const sat=saturation<.08?0:Math.min(.56,Math.max(.42,saturation*.72));
    function rgb(l) {
      const a=sat*Math.min(l,1-l);
      return [0,8,4].map(n=>{
        const k=(n+hue/30)%12;
        return Math.round(255*(l-a*Math.max(-1,Math.min(k-3,9-k,1))));
      });
    }
    // Search after conversion to 8-bit sRGB. Fill and label use separate
    // colors so white button captions remain legible in both themes.
    function find(limit, brighter=false) {
      let low=0, high=1;
      for(let i=0;i<12;i++) {
        const mid=(low+high)/2;
        if (luminance(rgb(mid))<limit) low=mid;
        else high=mid;
      }
      return "rgb("+rgb(brighter?high:low).join(", ")+")";
    }
    const amount=Math.min(100,Math.max(0,opacity))/100;
    return {
      "--monet-primary":find(.178-.055*amount),
      "--monet-ink":light?find(.092-.032*amount):find(.49+.22*amount,true),
      "--monet-hue":String(hue),
      "--monet-tint":neutral||!sat?"0%":"16%"
    };
  }

  function show(colors, message) {
    const root=document.documentElement;
    status=message;
    const hint=document.getElementById("monetStatus");
    if (hint && hint.textContent!==status) hint.textContent=status;
    if (!colors) {
      if (root.dataset.monet) {
        delete root.dataset.monet;
        for (const name of ["primary","ink","hue","tint"]) root.style.removeProperty("--monet-"+name);
      }
      activeKey="";
      return;
    }
    const key=Object.values(colors).join("/");
    if (activeKey===key) return;
    activeKey=key;
    for (const [name,value] of Object.entries(colors)) root.style.setProperty(name,value);
    root.dataset.monet="on";
  }

  function apply(settings, light, practice, url) {
    const mode=settings.monetMode;
    if (mode!=="auto" || !settings.backgroundEnabled) sample=null;
    function use(seed, source) {
      const colors=palette(seed,light,settings.monetNeutral,settings.backgroundOpacity ?? 50);
      show(colors,colors ? source+" · "+seed.toUpperCase() : "取色不可用，已恢复默认配色。");
    }
    if (mode==="custom") return use(settings.monetColor,"自选颜色");
    if (mode!=="auto") return show(null,"");
    if (!settings.backgroundEnabled) {
      if (Object.hasOwn(practiceColors,practice)) return use(practiceColors[practice],"互动背景");
      return show(null,"请先启用自定义背景或互动背景。");
    }
    if (sample?.url===url) {
      sample.apply=use;
      if (sample.seed!==undefined) use(sample.seed,"背景主色");
      return;
    }
    show(null,"正在读取背景主色…");
    const entry=sample={url,apply:use};
    const image=new Image();
    function finish(seed) {
      if (sample!==entry) return;
      entry.seed=seed;
      entry.apply(seed,"背景主色");
    }
    image.onload=()=>{
      if (sample!==entry) return;
      try {
        const canvas=document.createElement("canvas");
        canvas.width=canvas.height=32;
        const ctx=canvas.getContext("2d");
        ctx.drawImage(image,0,0,32,32);
        finish(dominant(ctx.getImageData(0,0,32,32).data));
      } catch { finish(""); }
    };
    image.onerror=()=>finish("");
    image.src=url;
  }
  return {apply, palette, dominant, status:()=>status};
})();
