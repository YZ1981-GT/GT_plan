import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'
import { resolve } from 'path'

// Node 22+ 自带实验性 localStorage，会盖住 jsdom 的实现（Node 26 默认开启，98 个用例因此失败）；
// Node 20 不认这个参数，所以只在 22 及以上传入。
const nodeMajor = Number(process.versions.node.split('.')[0])
const workerExecArgv = nodeMajor >= 22 ? ['--no-experimental-webstorage'] : []

export default defineConfig({
  plugins: [vue()],
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    /** 全量并行时易出现动态 import/挂载超时；提高默认超时并限制并发 */
    testTimeout: 15000,
    hookTimeout: 15000,
    fileParallelism: true,
    maxWorkers: 4,
    poolOptions: {
      forks: { execArgv: workerExecArgv },
      threads: { execArgv: workerExecArgv },
    },
    include: ['**/*.{test,spec}.?(c|m)[jt]s?(x)', '**/*.pbt.spec.?(c|m)[jt]s?(x)'],
    exclude: ['e2e/**', 'e2e-uat/**', 'e2e-readonly/**', 'tests/**', 'scripts/**', 'node_modules/**', 'eslint-rules/**', '**/*.e2e.spec.ts'],
    /** 让 Vite 转译 element-plus（而非交给 Node 原生 ESM）。inline 后测试环境与生产用同一套模块解析逻辑，校验真实生效。 */
    server: {
      deps: {
        inline: ['element-plus'],
      },
    },
  },
  resolve: {
    alias: {
      '@': resolve(__dirname, 'src'),
      '@fixtures': resolve(__dirname, '../../backend/tests/fixtures'),
    },
  },
})
