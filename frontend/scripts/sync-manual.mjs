// Copies the repository-root user manual (the source of truth) into the
// frontend bundle. Docker builds only see ./frontend, so the copy is committed;
// when the root file is unavailable the committed copy is used as-is.
import { copyFileSync, existsSync, mkdirSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const frontendDir = join(dirname(fileURLToPath(import.meta.url)), '..')
const source = join(frontendDir, '..', 'Magnus_Web_Application_User_Manual.md')
const target = join(frontendDir, 'src', 'content', 'userManual.md')

if (!existsSync(source)) {
  console.log('sync-manual: root manual not found; using committed src/content/userManual.md')
} else if (existsSync(target) && readFileSync(source).equals(readFileSync(target))) {
  console.log('sync-manual: src/content/userManual.md is up to date')
} else {
  mkdirSync(dirname(target), { recursive: true })
  copyFileSync(source, target)
  console.log('sync-manual: copied Magnus_Web_Application_User_Manual.md to src/content/userManual.md')
}
