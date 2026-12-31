"""Browser-local color derivation should neither alter task settings nor depend on a live image service."""
import shutil
import subprocess
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which("node"), "node is not available")
class MonetTest(unittest.TestCase):
    def check_js(self, code):
        script = """
const assert = require("node:assert/strict");
const css=new Map(), images=[], root={dataset:{}, style:{
  setProperty:(k,v)=>css.set(k,v), removeProperty:k=>css.delete(k)
}};
let sampled=0, pixels=[255,100,40,255];
const document={documentElement:root,getElementById:()=>null,createElement:()=>({
  getContext:()=>({drawImage(){sampled++},getImageData:()=>({data:pixels})})
})};
class Image {constructor(){images.push(this)}}
""" + (Path(__file__).resolve().parents[1]/"web/views/settings/monet.js").read_text("utf-8") + "\n" + code
        result = subprocess.run(["node"], input=script, capture_output=True, encoding="utf-8", timeout=12)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_extreme_seeds_and_high_opacity_keep_text_and_button_contrast(self):
        self.check_js(r"""
function lum(rgb) {
  const c=rgb.match(/[0-9]+/g).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);
  return c[0]*.2126+c[1]*.7152+c[2]*.0722;
}
for (const seed of ["#ffffff","#000000","#fff200","#00ff00","#ff0000","#ff00ff","#0801fa","#777777","#00ffff"]) {
  for(const opacity of [0,20,50,81,100]) for (const light of [true,false]) {
    const colors=MaaMonet.palette(seed,light,false,opacity);
    const primary=lum(colors["--monet-primary"]), ink=lum(colors["--monet-ink"]);
    assert.ok(1.05/(primary+.05)>=4.5);
    assert.ok((light ? (lum("224 224 224")+.05)/(ink+.05) : (ink+.05)/(lum("55 55 55")+.05))>=4.5);
    if (seed==="#777777") assert.equal(colors["--monet-tint"],"0%");
    const plain=MaaMonet.palette(seed,light,true,opacity);
    assert.equal(plain["--monet-tint"],"0%");
    assert.equal(plain["--monet-primary"],colors["--monet-primary"]);
  }
}
assert.equal(MaaMonet.palette("url(unknown)",true,true,0),null);
assert.equal(MaaMonet.dominant([255,255,255,0, 14,15,16,255, 16,17,18,255]),"#0f1011");
""")

    def test_stale_decodes_cannot_override_a_new_wallpaper_or_a_manual_color(self):
        self.check_js(r"""
const settings={monetMode:"auto",backgroundEnabled:true,backgroundOpacity:30};
MaaMonet.apply(settings,true,"","first");
MaaMonet.apply(settings,true,"","second");
MaaMonet.apply(settings,false,"","second");
assert.equal(images.length,2);
images[0].onload();
assert.equal(css.size,0);
images[1].onload();
assert.equal(css.get("--monet-ink"),MaaMonet.palette("#ff6428",false,false,30)["--monet-ink"]);
for(let i=0;i<=100;i++) MaaMonet.apply({...settings,backgroundOpacity:i},true,"","second");
assert.equal(images.length,2);
assert.equal(sampled,1);
assert.equal(css.get("--monet-primary"),MaaMonet.palette("#ff6428",true,false,100)["--monet-primary"]);
MaaMonet.apply(settings,false,"","third");
assert.equal(css.size,0);
MaaMonet.apply({monetMode:"custom",monetColor:"#145ABE"},true);
images[2].onerror();
assert.ok(MaaMonet.status().includes("#145ABE"));
MaaMonet.apply(settings,true,"","fourth");
images[3].onerror();
assert.match(MaaMonet.status(),/恢复默认/);
assert.equal(css.size,0);
MaaMonet.apply(settings,true,"","fifth");
MaaMonet.apply({monetMode:"off"},true);
images[4].onload();
assert.equal(sampled,1);
assert.equal(css.size,0);
assert.equal(root.dataset.monet,undefined);
""")

    def test_interactive_fallback_switches_and_neutral_masks_do_not_request_images(self):
        self.check_js(r"""
const prefs={monetMode:"auto",backgroundEnabled:false,monetNeutral:true};
const accents=new Set();
for(const practice of ["solar","ridge","tide"]) {
  MaaMonet.apply(prefs,false,practice,"unused");
  assert.equal(css.get("--monet-tint"),"0%");
  accents.add(css.get("--monet-primary"));
}
assert.equal(accents.size,3);
for(const practice of ["", "constructor", "unknown"]) {
  MaaMonet.apply(prefs,false,practice,"unused");
  assert.equal(root.dataset.monet,undefined);
}
assert.equal(images.length,0);
""")
