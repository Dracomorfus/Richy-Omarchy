// Check one button flow on a trusted local page or the bundled demo.
import {mkdtemp, readFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {existsSync} from 'node:fs'

const [url, name, result, ...extra] = process.argv.slice(2)
if (extra.length || ![url, name, result].every(x => x?.trim()) || name === result) {
  throw Error('Supply demo or a loopback URL, button name and distinct new result text.')
}
const target = url === 'demo' ? null : new URL(url)
if (target && (!['http:', 'https:'].includes(target.protocol) ||
    !['127.0.0.1', 'localhost', '[::1]'].includes(target.hostname) ||
    target.username || target.password)) throw Error('Use a local development server.')

const {chromium} = await import('playwright-core')
const candidates = process.platform === 'win32' ? [] : [
  '/usr/bin/chromium', '/usr/bin/google-chrome-stable', '/usr/bin/google-chrome',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge'
]
if (process.platform === 'win32') {
  for (const root of [process.env['ProgramFiles(x86)'], process.env.ProgramFiles, process.env.LOCALAPPDATA]) {
    if (!root) continue
    candidates.push(join(root, 'Microsoft/Edge/Application/msedge.exe'), join(root, 'Google/Chrome/Application/chrome.exe'))
  }
}
const executablePath = candidates.find(existsSync)
if (!executablePath) throw Error('Install Chromium, Chrome or Microsoft Edge in its standard location.')
const captures = await mkdtemp(join(tmpdir(), 'web-designer-'))
console.log(JSON.stringify({captures}))
const browser = await chromium.launch({executablePath, chromiumSandbox:true, headless:true})

async function check(width, touch) {
  const context = await browser.newContext({
    viewport:{width, height:touch ? 740 : 900}, hasTouch:touch, isMobile:touch,
    reducedMotion:touch ? 'reduce' : 'no-preference', serviceWorkers:'block', acceptDownloads:false
  })
  try {
    context.setDefaultTimeout(5000)
    await context.route('**/*', route => {
      const request = new URL(route.request().url())
      return target && request.origin === target.origin ? route.continue() : route.abort()
    })
    await context.routeWebSocket('**/*', ws => ws.close())
    const page = await context.newPage()
    if (target) {
      if (!(await page.goto(target.href))?.ok()) throw Error('Local page failed to load.')
    } else await page.setContent(await readFile(new URL('demo.html', import.meta.url), 'utf8'))
    const button = page.getByRole('button', {name, exact:true})
    const outcome = page.getByText(result, {exact:true}).filter({visible:true})
    const layout = async stage => {
      const good = await page.evaluate(w =>
        innerWidth === w && document.documentElement.scrollWidth <= w + 1, width)
      if (!good) throw Error(`Check viewport or horizontal overflow at ${width}px ${stage} activation.`)
    }
    await button.waitFor({state:'visible'})
    await layout('before')
    let tabs = 0
    if (!touch) {
      while (!await button.evaluate(el => el === document.activeElement)) {
        if (++tabs > 50) throw Error('Button unreachable within 50 Tab presses.')
        await page.keyboard.press('Tab')
      }
    }
    await page.screenshot({path:join(captures, `${width}-before.png`)})
    if (await outcome.count()) throw Error('Result already visible before activation.')
    if (touch) await button.tap()
    else await page.keyboard.press('Enter')
    await outcome.waitFor({state:'visible'})
    // Allow the native tap highlight to fade before capturing the settled state.
    if (touch) await page.waitForTimeout(200)
    const inView = await outcome.evaluate(el => {
      const r = el.getBoundingClientRect()
      return el.checkVisibility({opacityProperty:true, visibilityProperty:true}) &&
        r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight
    })
    if (!inView) throw Error('Result is hidden or outside the viewport.')
    await layout('after')
    await page.screenshot({path:join(captures, `${width}-after.png`)})
    console.log(JSON.stringify({width, input:touch ? 'touch' : 'keyboard', tabs, status:'pass'}))
  } finally {
    await context.close()
  }
}

try {
  await check(320, true)
  await check(1280, false)
} finally {
  await browser.close()
}
