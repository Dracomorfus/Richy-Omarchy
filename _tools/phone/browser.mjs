// A single isolated, sandboxed Chromium context. Line-delimited requests stay on private pipes.
import {chromium} from 'playwright-core'
import {createInterface} from 'node:readline'
import {readFile} from 'node:fs/promises'
const profiles = JSON.parse(await readFile(new URL('./profiles.json', import.meta.url)))
const fixture = await readFile(new URL('./demo.html', import.meta.url), 'utf8')
const browser = await chromium.launch({executablePath: process.env.RICHY_BROWSER,
  chromiumSandbox: true, headless: true, args: ['--disable-background-networking']})
let page, context, profile, landscape
function size() {
  const {width, height}=profiles[profile]
  return landscape ? {width:height,height:width} : {width,height}
}
async function navigate(url) {
  if (url === 'demo') {
    await page.goto('about:blank')
    await page.setContent(fixture)
    return
  }
  const target=new URL(url)
  if (!['http:','https:'].includes(target.protocol) || target.username || target.password) throw Error('URL rejected')
  const response=await page.goto(url, {waitUntil:'domcontentloaded', timeout:22000})
  if (!response || !response.ok()) throw Error('Page failed to load')
  await page.waitForLoadState('load',{timeout:4000}).catch(()=>{})
}
async function dispatch(q) {
  switch(q.action) {
    case 'new': {
      if (!Object.hasOwn(profiles, q.profile)) throw Error('Unknown profile')
      profile=q.profile
      landscape=Boolean(q.landscape)
      if(context) await context.close()
      const version=browser.version().split('.')[0]
      context=await browser.newContext({viewport:size(), deviceScaleFactor:profiles[profile].scale,
        isMobile:true, hasTouch:true, acceptDownloads:false,
        userAgent:'Mozilla/5.0 (Linux; Android 16; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/'+version+'.0.0.0 '+(profile==='tablet'?'':'Mobile ')+'Safari/537.36'})
      context.setDefaultTimeout(5000)
      page=await context.newPage()
      page.on('popup', p=>p.close().catch(()=>{}))
      await navigate(q.url)
      break
    }
    case 'go': await navigate(q.url); break
    case 'rotate': landscape=!landscape; await page.setViewportSize(size()); break
    case 'back': await page.goBack({waitUntil:'domcontentloaded'}); break
    case 'tap': await page.touchscreen.tap(q.x,q.y); break
    case 'tap-button': {
      const button=page.getByRole('button',{name:q.name, exact:true})
      try { await button.tap({timeout:5000}) }
      catch { return {error:'Could not tap a unique, enabled button. Check the accessible name and overlays.'} }
      break
    }
    case 'expect-text': {
      const item=page.getByText(q.text,{exact:true}).filter({visible:true})
      try {
        await item.waitFor({state:'visible',timeout:5000})
        const visible=await item.evaluate(el=>{
          const b=el.getBoundingClientRect()
          return b.left<innerWidth && b.top<innerHeight && b.right>0 && b.bottom>0
        })
        if(!visible) return {error:'Expected text is outside the viewport.'}
      } catch { return {error:'Expected one visible match for the requested text.'} }
      break
    }
    case 'scroll': await page.mouse.move(q.x,q.y); await page.mouse.wheel(0,q.dy); break
    case 'text': await page.keyboard.insertText(q.text); break
    case 'key': await page.keyboard.press(q.key); break
    case 'frame': break
    default: throw Error('Unknown request')
  }
  if(q.action!=='frame') await page.waitForTimeout(150)
  const meta=await page.evaluate(()=>({viewport:innerWidth, layout:document.documentElement.scrollWidth,
    touch:navigator.maxTouchPoints>0}))
  const data=await page.screenshot({type:'png',scale:'css',timeout:6000})
  return {profile,landscape,...size(),...meta,png:data.toString('base64')}
}
try {
  for await (const line of createInterface({input:process.stdin,crlfDelay:Infinity})) {
    try { console.log(JSON.stringify(await dispatch(JSON.parse(line)))) }
    catch { console.log(JSON.stringify({error:'Could not render the page or perform the requested action.'})) }
  }
} finally {await browser.close()}
