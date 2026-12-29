"""Local fixtures only. No emulator, adapter session or paint operation."""
import base64
import io
import shutil
import subprocess
import unittest
from pathlib import Path

from PIL import Image

from app.image_tools import PIXEL_PALETTE, pixel_paint
from app.models import ImageToolRequest, ToolRequest
from app.tool_tasks import tool_append_call


def encoded(image):
    out = io.BytesIO()
    image.save(out, "PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def preview(image, **params):
    request = ImageToolRequest(image_base64=encoded(image), **params)
    return pixel_paint(request.image_base64, **request.model_dump(exclude={"image_base64"}))


class PixelPaintTest(unittest.TestCase):
    def test_exact_art_keeps_border_and_white_only_changes_groups(self):
        image = Image.new("RGBA", (24, 24))
        for i, color in enumerate(PIXEL_PALETTE):
            image.putpixel((i % 20 + 2, i // 20 + 8), (*color, 255))
        legacy = preview(image)
        filtered = preview(image, paint_white=False, trim_border=True, dither="none")
        self.assertEqual(legacy["preview"], filtered["preview"])
        self.assertEqual(legacy["painted_cells"], 576)
        self.assertEqual(filtered["painted_cells"], 39)
        self.assertEqual(filtered["skipped_white"], 537)
        self.assertEqual(filtered["groups"], [
            {"color": c, "points": [[c % 20 + 2, c // 20 + 8]]} for c in range(40) if c != 3
        ])
        call = tool_append_call(ToolRequest(tool="pixel_paint", params={"groups": filtered["groups"]}))
        self.assertEqual(call.params["task_names"], ["MiniGame@PixelPaint@Begin"])
        self.assertEqual(call.params["params"]["pixel_paint"], {
            "groups": filtered["groups"], "swipe": True, "grid_delay": 0,
        })

    def test_all_transparent_all_white_and_brightness(self):
        for source in ("white", (0, 0, 0, 0)):
            image = Image.new("RGBA", (60, 28), source)
            empty = preview(image, paint_white=False, trim_border=True, dither="illustration")
            self.assertEqual((empty["groups"], empty["skipped_white"]), ([], 576))
            with self.assertRaises(ValueError):
                tool_append_call(ToolRequest(tool="pixel_paint", params={"groups": empty["groups"]}))
            black = preview(image, paint_white=False, dither="illustration", brightness=0)
            self.assertEqual(black["painted_cells"], 576)
            self.assertEqual(black["groups"][0]["color"], 0)

    def test_trim_handles_low_alpha_and_near_white_and_preserves_fit(self):
        image = Image.new("RGBA", (72, 72), (250, 255, 251, 255))
        image.putpixel((0, 0), (0, 0, 0, 15))
        image.paste((34, 34, 34, 255), (12, 24, 60, 48))
        for fit, count in (("cover", 576), ("contain", 288), ("stretch", 576)):
            result = preview(image, trim_border=True, paint_white=False, fit=fit)
            self.assertEqual(result["painted_cells"], count)
            self.assertEqual([g["color"] for g in result["groups"]], [0])
            self.assertEqual(result["groups"][0]["points"][0], [0, 6 if fit == "contain" else 0])

    def test_illustration_smooths_weak_noise_and_preserves_edges(self):
        image = Image.new("RGB", (24, 24), (247, 247, 247))
        image.putpixel((13, 5), (249, 249, 249))
        image.putpixel((10, 9), PIXEL_PALETTE[0])
        plain = preview(image, dither="none")
        self.assertEqual(plain["groups"][1], {"color": 3, "points": [[13, 5]]})
        illustration = preview(image, dither="illustration")
        self.assertEqual(illustration["groups"][0], {"color": 0, "points": [[10, 9]]})
        self.assertEqual([g["color"] for g in illustration["groups"]], [0, 11])

    def test_dither_direction_weights_compatibility_and_swipe_order(self):
        image = Image.new("RGB", (24, 24), (123, 157, 199))
        fs, atkinson = (preview(image, dither=mode) for mode in ("floyd_steinberg", "atkinson"))
        self.assertEqual(preview(image, dither=True), fs)
        self.assertEqual(preview(image, dither=False), preview(image, dither="none"))
        self.assertEqual(fs["groups"][0]["color"], 31)
        self.assertEqual(fs["groups"][0]["points"][:12], [[x, 1] for x in range(0, 24, 2)])
        self.assertEqual(atkinson["groups"][0]["points"][:6], [[x, 1] for x in (1, 3, 6, 7, 10, 11)])
        for result in (fs, atkinson):
            cells = set()
            for group in result["groups"]:
                keys = [24 * y + x for x, y in group["points"]]
                self.assertEqual(keys, sorted(keys))
                cells.update(keys)
            self.assertEqual(cells, set(range(576)))

    def test_rejects_unknown_modes_and_invalid_options(self):
        for opts in ({"dither": "unsupported"}, {"fit": "crop"}, {"brightness": -1}, {"paint_white": "maybe"}):
            with self.assertRaises(ValueError):
                ImageToolRequest(image_base64="fixture", **opts)

    def test_pixel_callbacks_show_bounded_progress_and_only_complete_on_valid_counts(self):
        from unittest.mock import Mock
        from app.events import EventBus
        from app.logs import MaaLogService
        from app.maa_adapter import OfficialMaaAdapter

        logs = MaaLogService(EventBus())
        adapter = Mock(_log_service=logs)
        for done, total, color in [(1, 20, 4), (2, 20, -1), (20, 20, 3),
                                   (1, 0, 0), (577, 577, 0), (True, 1, 0), (3, 2, 1)]:
            payload = {"details": {"done": done, "total": total, "color": color}}
            OfficialMaaAdapter._append_extra_info_log(adapter, "PixelPaintProgress", payload, {"what": "PixelPaintProgress"})
        items = [item for card in logs.cards() for item in card["items"]]
        self.assertEqual(items[0]["content"], "像素画 1/20 · 色号 4")
        self.assertEqual(items[0]["raw"]["pixel_color"], "#d32f36")
        self.assertEqual(items[1]["content"], "像素画 2/20")
        self.assertNotIn("pixel_color", items[1]["raw"])
        self.assertEqual((items[2]["content"], items[2]["color_key"]), ("像素画完成", "SuccessLogBrush"))
        self.assertEqual([item["color_key"] for item in items[3:]], ["WarningLogBrush"] * 4)

    @unittest.skipUnless(shutil.which("node"), "node is not available")
    def test_stale_file_cannot_replace_a_later_source_or_restore_cleared_data(self):
        script = r"""
        const fs=require("fs"),vm=require("vm"),assert=require("node:assert/strict");
        let readers=[];
        const ctx={renderToolsView:()=>{},FileReader:class {
          readAsDataURL(file) {this.result=file.data; readers.push(this);}
        }};
        vm.createContext(ctx);
        const run=source=>vm.runInContext(source,ctx);
        for (const file of ["modern","pixelSource"]) run(fs.readFileSync("web/views/tools/"+file+".js","utf8"));
        (async()=>{
          const pixel=run("PIXEL_STATE");
          assert.deepEqual(Array.from(run("pixelGraphemes('A\\u0301BCDE')")),["A\u0301","B","C","D"]);
          const first=run("loadPixelSource({type:'image/png',size:1,data:'first'})");
          const second=run("loadPixelSource({type:'image/png',size:1,data:'second'})");
          readers[1].onload();await second;
          readers[0].onload();await first;
          assert.equal(pixel.image,"second");
          const third=run("loadPixelSource({type:'image/png',size:1,data:'third'})");
          run("clearPixelSource()");
          readers[2].onload();await third;
          assert.equal(pixel.image,"");
          assert.equal(pixel.groups,null);
          await assert.rejects(run("loadPixelSource({type:'text/html',size:10})"));
          await assert.rejects(run("loadPixelSource({type:'image/png',size:8388609})"));
          assert.equal(readers.length,3);
        })().catch(e=>{console.error(e);process.exitCode=1;});
        """
        completed = subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1],
                                   capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(completed.returncode, 0, completed.stderr)

    @unittest.skipUnless(shutil.which("node"), "node is not available")
    def test_browser_rechecks_preview_before_dispatch(self):
        script = r"""
        const fs=require("fs"),vm=require("vm"),assert=require("node:assert/strict");
        let response, request, confirms=0;
        const context={assert,renderToolsView:()=>{},window:{confirm:()=>{confirms++;return false;}},
          api:async(path,opts)=>{
            assert.equal(path,"/api/tools/pixel/preview");
            request=JSON.parse(opts.body);
            return response;
          }};
        vm.createContext(context);
        const run=source=>vm.runInContext(source,context);
        run(fs.readFileSync("web/views/tools/modern.js","utf8"));
        (async()=>{
          const pixel=run("PIXEL_STATE");
          Object.assign(pixel,{image:"test",swipe:false,grid_delay:23});
          response={preview:"data:image/png;base64,YQ==",groups:[],painted_cells:0,skipped_white:576};
          await run("convertPixelPaint()");
          assert.equal(request.dither,"illustration");
          assert.equal(request.paint_white,false);
          assert.equal(request.trim_border,true);
          assert.equal(request.image_base64,"test");
          assert.equal(request.grid_delay,undefined);
          await assert.rejects(run("runModernTool('pixel_paint')"));
          assert.equal(confirms,0);
          response={...response,groups:[{color:1,points:[[0,0]]}],painted_cells:1,skipped_white:575};
          await run("convertPixelPaint()");
          await run("runModernTool('pixel_paint')");
          assert.equal(confirms,1);
          for (const group of [{color:3,points:[[0,0]]},{color:1,points:[[24,0]]},
                               {color:1,points:[[0,0],[0,0]]},{color:41,points:[[0,0]]}]) {
            response={...response,groups:[group]};
            await assert.rejects(run("convertPixelPaint()"));
            assert.equal(pixel.preview,"");
            assert.equal(pixel.groups,null);
          }
          pixel.paint_white=true;
          response={...response,groups:[{color:3,points:[[0,0]]}]};
          await assert.rejects(run("convertPixelPaint()"));
          assert.equal(confirms,1);
        })().catch(e=>{console.error(e);process.exitCode=1;});
        """
        completed = subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1],
                                   capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(completed.returncode, 0, completed.stderr)
