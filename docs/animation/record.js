const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch({executablePath:'/usr/bin/google-chrome'});
  const pg = await b.newPage({viewport:{width:1280,height:900}});
  await pg.goto('http://localhost:8791/index.html'); await pg.waitForTimeout(1500);
  await pg.addStyleTag({content:'.ctrl{display:none!important} .stage{margin-top:0!important}'});
  const sc = await pg.evaluate(()=>window.__scenes);
  const end = sc[sc.length-1][1], fps = 8;
  const el = await pg.$('.stage');
  let i = 0;
  for (let t = 0; t <= end; t += 1/fps) {
    await pg.evaluate(t=>window.__seek(t), t);
    await el.screenshot({path:`/tmp/anim/rec/f${String(i++).padStart(4,'0')}.png`});
  }
  console.log(i, end); await b.close();
})();
