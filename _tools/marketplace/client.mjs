// Local-only, read-only API Anything. The caller supplies a disposable home.
import { readFileSync, readlinkSync } from "node:fs"
import { execFileSync } from "node:child_process"
import { fileURLToPath } from "node:url"
import { Client } from "@modelcontextprotocol/sdk/client/index.js"
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js"

const {recipe, args, learn, site, op, browse, url, response} = JSON.parse(readFileSync(0, "utf8"))
const client = new Client({name: "richy-social", version: "1"})
const server = fileURLToPath(new URL("./node_modules/api-anything/dist/cli.js", import.meta.url))
const transport = new StdioClientTransport({
  command: process.execPath, args: [server, "mcp", "--wait", "15s"],
  env: {...process.env, API_ANYTHING_LOCAL_ONLY: "1", API_ANYTHING_BROWSER_ROOTS: "[]"},
  stderr: "ignore"
})

const attempts = []
const placement = {}
function checkRedditWindow(profile) {
  const instance = process.env.HYPRLAND_INSTANCE_SIGNATURE ? [] : ["-i", "0"]
  const hypr = command => JSON.parse(execFileSync("hyprctl", [...instance, "-j", command],
    {encoding:"utf8", timeout:4000, maxBuffer:4194304}))
  const pid = Number(readlinkSync(profile + "/SingletonLock").split("-").pop())
  const windows = hypr("clients").filter(w => w.pid === pid && w.mapped)
  if (!windows.length || windows.some(w => w.workspace.id !== 3 || w.class !== "richy-social"))
    return false
  if (hypr("locked").locked || hypr("monitors").some(m => m.activeWorkspace.id === 3) ||
      hypr("activewindow").address !== process.env.RICHY_FOCUS) return false
  placement.workspace = 3
  return true
}
async function call(name, params) {
  const now = Date.now()
  const response = await client.callTool({name, arguments: params})
  const data = response.structuredContent ?? JSON.parse(response.content[0].text)
  const status = data.class === "pending" ? "pending" : data.ok === true ? "pass" : "fail"
  const attempt = {name, status, ms: Date.now() - now}
  if (name === "call_operation") {
    attempt.arguments = params.site === site && params.op === op &&
      JSON.stringify(params.args) === JSON.stringify(args) &&
      (site !== "marketplace" || recipe.trigger === "https://www.facebook.com/marketplace/chicago/search/?query={query}")
  }
  attempts.push(attempt)
  return data
}
async function run(name, args) {
  let result = await call(name, args)
  for (let i = 0; i < 5 && result.class === "pending" && result.job; i++) {
    result = await call("get_job", {job: result.job})
  }
  return result
}
async function search() {
  await client.connect(transport)
  const tools = (await client.listTools()).tools.map(t => t.name)
  if (tools.includes("call_write_operation")) throw Error("unexpected write access")
  if (learn) {
    const r = await run("learn_site", recipe)
    if (!r.ok || r.proof?.holdout?.ok !== true || r.proof?.cleanReplay !== "ok" || r.shared?.shared !== false)
      return {ok:false, class:"learning_failed", wall:r.wall}
  }
  const r = await run("call_operation", {site, op, args, maxTier: process.env.API_ANYTHING_CDP ? 3 : 1})
  return {ok:r.ok, class:r.class, wall:r.wall, data:r.data}
}
async function browserRead() {
  const {chromium} = await import("playwright-core")
  const {extract} = await import("./node_modules/api-anything/dist/extract.js")
  const start = Date.now()
  const endpoint = process.env.API_ANYTHING_CDP
  const profile = process.env.RICHY_REDDIT_PROFILE
  const origin = new URL(url).origin
  if (!["https://www.facebook.com","https://www.reddit.com","https://www.instagram.com"].includes(origin))
    throw Error("Unexpected site")
  const options = {serviceWorkers:"block", acceptDownloads:false}
  let browser, context
  try {
    if (profile) {
      if (origin !== "https://www.reddit.com" || endpoint || learn) throw Error("Invalid profile use")
      context = await chromium.launchPersistentContext(profile, {
        ...options, executablePath:process.env.API_ANYTHING_BROWSER, chromiumSandbox:true,
        // Keep the same OS key storage as the interactive Chrome window.
        ignoreDefaultArgs:["--password-store=basic", "--use-mock-keychain"],
        args:["--class=richy-social", "--ozone-platform=x11", "--disable-sync"],
        headless:false, viewport:null, timeout:18000
      })
      if (!checkRedditWindow(profile)) return {ok:false,class:"unavailable",reason:"placement_or_focus"}
    } else {
      if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(endpoint)) throw Error("No isolated browser")
      browser = await chromium.connectOverCDP(endpoint)
      context = await browser.newContext(options)
    }
    const page = context.pages()[0] ?? await context.newPage()
    const doc = await page.goto(url, {waitUntil:"domcontentloaded",timeout:30000})
    if (!doc?.ok() || new URL(page.url()).origin !== origin ||
        /prove your humanity|security check|captcha/i.test(await page.title()) ||
        /\/(login|challenge|checkpoint|accounts\/login)\b/.test(new URL(page.url()).pathname))
      return {ok:false,class:"blocked"}
    if (new URL(page.url()).pathname !== new URL(url).pathname)
      return {ok:false,class:"drift"}
    const body = await doc.text()
    let data = extract(response, body, url)
    if (response.format === "html" && !data?.length) {
      await page.waitForSelector(response.html.items,{timeout:4500}).catch(()=>{})
      data = extract(response, await page.content(), url)
    }
    if (origin === "https://www.reddit.com" && !data?.length) {
      const results = page.locator('a[href*="/comments/"]:visible')
      data = await results.evaluateAll(links => {
        const entries = new Map()
        for (const link of links) {
          const match = link.pathname.match(/^\/r\/(\w+)\/comments\/(\w+)\/[^/]+\/?$/)
          const title = link.innerText?.trim()
          if (!match || link.origin !== location.origin || !title || title.length < 5 ||
              title.includes("\n") || /^(?:comments?|share|\d+ comments?)$/i.test(title)) continue
          if ((entries.get(match[2])?.title.length ?? 0) < title.length)
            entries.set(match[2],{title, subreddit:"r/"+match[1], url:link.origin+link.pathname})
        }
        return [...entries.values()].slice(0,25)
      })
    }
    if (!data || (Array.isArray(data) && !data.length)) {
      const text = await page.locator("body").innerText({timeout:3000})
      return {ok:false,class:/blocked|log in|sign in|captcha|please wait|prove your humanity|complete the challenge/i.test(text)?"blocked":"drift"}
    }
    return {ok:true, data}
  } finally {
    attempts.push({name:"browser_read",ms:Date.now()-start})
    await context?.close()
    await browser?.close()
  }
}
try {
  const result = await (browse ? browserRead() : search())
  if (browse) attempts[0].status = result.ok ? "pass" : "fail"
  console.log(JSON.stringify({...result, attempts, ...placement}))
} catch {
  if (browse && attempts.length) attempts[0].status = "fail"
  console.log(JSON.stringify({ok:false, class:"transport_error", attempts}))
} finally {
  await client.close()
}
