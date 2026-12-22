import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import ts from 'typescript'
import { Script } from 'node:vm'

const root = new URL('../../src/zzzod_adapter/ui/', import.meta.url)
const { pages } = JSON.parse(readFileSync(new URL('manifest.json', root), 'utf8'))

for (const [name, { web }] of Object.entries(pages)) {
  test(name, () => {
    const js = readFileSync(new URL(web.entry, root), 'utf8')
    assert.ok(js.includes('__AUTO_MAS_PLUGIN_MODULE__'))
    new Script(js, { filename: web.entry })
    for (const style of web.styles) {
      const css = readFileSync(new URL(style, root), 'utf8')
      assert.ok(css.trim().length > 0)
    }
  })
}

test('packaged replay controls resolve relative config keys in every shipped locale', () => {
  const js = readFileSync(new URL(pages.script.web.entry, root), 'utf8')
  const paths = Array.from(js.matchAll(/\.t\(["'`]([^"'`]*failure_replay_enabled\.(?:label|tip))["'`]\)/g), m => m[1])
  assert.deepEqual(paths.sort(), ['run.failure_replay_enabled.label', 'run.failure_replay_enabled.tip'])
  for (const locale of ['zh-CN', 'en-US', 'zh-TW', 'de-DE', 'ja-JP', 'sv-SE']) {
    const catalog = JSON.parse(readFileSync(new URL('../i18n/' + locale + '.json', root), 'utf8'))
    for (const path of paths) assert.ok(catalog['plugins.zzzod_adapter.script.config.' + path], locale + ': ' + path)
  }
})

test('task options translate only display metadata, never values or a user-named preset', async () => {
  const source = readFileSync(new URL('../src/shared/panelLabels.ts', import.meta.url), 'utf8')
  const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } })
  const { taskOptions, taskTitle } = await import('data:text/javascript;base64,' + Buffer.from(outputText).toString('base64'))
  const catalog = JSON.parse(readFileSync(new URL('../i18n/en-US.json', root), 'utf8'))
  const panel = { t: key => catalog['plugins.zzzod_adapter.' + key] ?? key }
  const raw = [{ label: '随机', value: '随机', builtin: true }, { label: '随机', value: 'my-agent' }]
  assert.equal(taskTitle(panel, '每周计划次数'), 'Planned runs per week')
  assert.equal(taskTitle(panel, 'future field'), 'future field')
  assert.deepEqual(taskOptions(panel, raw), [
    { label: 'Random', value: '随机', builtin: true }, { label: '随机', value: 'my-agent' }
  ])
  assert.equal(raw[0].label, '随机')
})
