// Exercise the generated local page with keyboard input in a disposable profile.
import { chromium } from "../../_tools/marketplace/node_modules/playwright-core/index.mjs"
import { pathToFileURL } from "node:url"
import assert from "node:assert/strict"

const browser = await chromium.launch({
  executablePath: "/opt/google/chrome/chrome",
  headless: true, chromiumSandbox: true
})
try {
  const page = await browser.newPage({offline:true})
  await page.goto(pathToFileURL(process.argv[2]).href)
  const buttons = page.getByRole("button")
  assert.equal(await buttons.count(),3)
  for (const [i,id] of ["bars","line","share"].entries()){
    await page.keyboard.press("Tab")
    assert.equal(await buttons.nth(i).evaluate(el=>el===document.activeElement),true)
    await page.keyboard.press("Enter")
    assert.equal(await page.locator("section:visible").count(),1)
    assert.equal(await page.locator("#"+id).isVisible(),true)
    assert.equal(await buttons.nth(i).getAttribute("aria-pressed"),"true")
  }
  assert.equal(await page.getByRole("cell",{name:"21",exact:true}).count(),1)
  assert.equal(await page.getByText("50.0%",{exact:true}).isVisible(),true)
  await page.getByText("Data · 3 rows",{exact:true}).focus()
  await page.keyboard.press("Space")
  assert.equal(await page.locator("table").isVisible(),false)
} finally {
  await browser.close()
}
