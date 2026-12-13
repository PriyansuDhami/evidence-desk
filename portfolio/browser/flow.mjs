import {chromium} from 'playwright-core'
import assert from 'node:assert/strict'
const browser=await chromium.launch({channel:'chrome',headless:true})
try{
 for(const width of [1366,390]){
  const page=await browser.newPage({viewport:{width,height:850}})
  page.setDefaultTimeout(7000)
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  page.on('console',entry=>{if(entry.type()==='error') errors.push(entry.text())})
  const click=name=>page.getByRole('button',{name,exact:true}).click()
  await page.goto(process.argv[2])
  await page.getByRole('textbox').fill('case_236')
  await page.locator('.list button').first().click()
  await click('Analyze request')
  await page.getByText('Decision rationale').waitFor()
  await page.locator('summary').first().click()
  for(const name of ['Metrics','Creative & tests','Evidence','Allocation']){
   await click(name)
   assert.ok((await page.locator('article').innerText()).length>15)
   assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),name+' overflow')
  }
  await click('Run again')
  await click('View run history')
  await page.locator('.recent').first().click()
  await page.getByText('Decision rationale').waitFor()
  console.log({width,errors})
  assert.deepEqual(errors,[])
  await page.close()
 }
} finally {await browser.close()}
