import { computed, inject, provide, reactive, ref, watch, type InjectionKey } from 'vue'
import { request } from '../api'
import { identityReady, identityUser } from '../identity-state'
import { libraryStatus } from '../api/library'
import { useI18n } from './locale'

type Progress = 'completed' | 'skipped'
type Defaults = { values: Record<string, string> }
type Guide = {
  key: string
  title: string
  route: RegExp
  selector: string
  intro: string
  steps: [string, string][]
}
const endpoint = '/api/v1/workspace-preferences'
const key: InjectionKey<ReturnType<typeof createGuides>> = Symbol('guides')

function createGuides() {
  const { bi } = useI18n()
  const owner = computed(() => identityReady.value && identityUser.value?.approval_status === 'approved' ? identityUser.value.id : '')
  const available = ref(false)
  const progress = reactive<Record<string, Progress>>({})
  const error = ref('')
  const active = ref('')
  const manual = ref(false)
  let revision = 0
  const modules = computed<Guide[]>(() => [
    {
      key: 'guideAgent', title: bi('智能体使用', 'Research agent'), route: /^\/(workbench|conversations)(\/|$)/, selector: '.conversation-layout',
      intro: bi('提出研究目标，跟踪执行过程，决定哪些操作可以继续。', 'Set a goal, follow the research plan and decide which actions may proceed.'),
      steps: [
        [bi('在输入框选择智能体模式。', 'Choose agent mode in the composer.'), bi('模式 · 智能体', 'Mode · Agent')],
        [bi('描述目标、数据范围和限制。', 'Describe your goal, sample and limits.'), bi('筛选 M45 周围 1° 内的亮星', 'Find bright stars within 1° of M45')],
        [bi('检查计划和授权请求，再核对来源。', 'Review the plan, permissions and sources.'), bi('计划 → 授权 → 来源', 'Plan → Approval → Sources')],
      ],
    },
    {
      key: 'guideCatalogs', title: bi('天文数据库', 'Astronomical catalogs'), route: /^\/catalogs(\/|$)/, selector: '.catalog-workspace',
      intro: bi('先用前 50 行检查筛选条件，再决定是否导出。', 'Check up to 50 rows before exporting your sample.'),
      steps: [
        [bi('选择星表，勾选编号和星等列。', 'Choose a catalog and select the ID and magnitude columns.'), '✓ source_id     ✓ G (mag)'],
        [bi('输入星等上限，按星等升序排列。', 'Set the magnitude limit and sort by increasing magnitude.'), 'G < 12     ↑ G'],
        [bi('核对单位，导出时沿用原条件和取数上限。', 'Verify units. Export uses your filters and row limit.'), bi('001   8.32 mag  ·  预览前 50 行', '001   8.32 mag  ·  First 50 rows')],
      ],
    },
    {
      key: 'guideLibrary', title: bi('公共图书馆', 'Shared library'), route: /^\/library(\/|$)/, selector: '.shared-library',
      intro: bi('按学科和类型查找图书或论文，在线阅读或下载已有格式。', 'Find books and papers by subject and type, then read or download available formats.'),
      steps: [
        [bi('筛选医学类图书。', 'Filter the catalog for medical books.'), bi('医学 · 图书', 'Medicine · Book')],
        [bi('选择 EPUB，打开目录切换章节。', 'Choose EPUB and use the contents to switch chapters.'), bi('PDF / EPUB → 目录 → 第 2 章', 'PDF / EPUB → Contents → Chapter 2')],
        [bi('将书目加入个人文献库，再写笔记。', 'Add the record to your personal library to take notes.'), bi('已加入 · 打开个人文献', 'Saved · Open personal record')],
      ],
    },
    {
      key: 'guideLiterature', title: bi('个人文献库', 'Personal library'), route: /^\/literature(\/|$)/, selector: '.literature-workspace',
      intro: bi('在这里整理私人文献、标签和阅读笔记。', 'Organize private publications, tags and reading notes.'),
      steps: [
        [bi('上传原文或导入一条书目。', 'Upload a file or import a record.'), 'PDF · EPUB · DOI'],
        [bi('核对题名、类型与学科分类。', 'Check the title, type and subject.'), bi('星团自行研究 · 天文学', 'Cluster motions · Astronomy')],
        [bi('在详情中添加标签并保存笔记。', 'Add tags and save notes from the details panel.'), bi('#星团   比较样本范围', '#clusters   Compare sample limits')],
      ],
    },
    {
      key: 'guidePapers', title: bi('论文协作', 'Collaborative writing'), route: /^\/papers(\/|$)/, selector: '.papers-workspace',
      intro: bi('与合作者编辑手稿，编译并查看结果。', 'Edit manuscripts with collaborators and check the compiled output.'),
      steps: [
        [bi('新建论文或打开已有手稿。', 'Create a paper or open an existing manuscript.'), 'main.tex'],
        [bi('编辑正文，从文献库添加引用。', 'Edit the text and insert a library citation.'), '\\cite{cluster2026}'],
        [bi('编译并核对 PDF 中的引用。', 'Compile and verify references in the PDF.'), 'main.tex → PDF · [1]'],
      ],
    },
    {
      key: 'guideImages', title: bi('天文图像库', 'Image library'), route: /^\/images(\/|$)/, selector: '.image-library',
      intro: bi('按天区查找图像，检查覆盖范围与原始数据。', 'Find images by position and check coverage and original data.'),
      steps: [
        [bi('输入天区中心与搜索半径。', 'Enter the center and search radius.'), '56.75°   +24.12°   5′'],
        [bi('在天图中查看图像足迹。', 'Inspect the image footprint on the sky map.'), bi('天区覆盖 · 2 幅', 'Coverage · 2 images')],
        [bi('打开预览并选择裁切区域。', 'Open a preview and select a cutout.'), 'FITS → 512 × 512 px'],
      ],
    },
    {
      key: 'guideProjects', title: bi('科研项目', 'Research projects'), route: /^\/projects\//, selector: '.project-view, .resource-page',
      intro: bi('在项目中管理课题文件、数据表和研究任务。', 'Keep files, tables and research tasks together in a project.'),
      steps: [
        [bi('从侧栏打开一个科研项目。', 'Open a project from the sidebar.'), bi('项目 · 近邻星团', 'Project · Nearby clusters')],
        [bi('进入资料与数据，查看文件和知识库。', 'Open project resources to inspect files and knowledge.'), 'sample.csv · notes.pdf'],
        [bi('在实验与成果中跟踪任务和输出。', 'Track tasks and outputs in project results.'), bi('计算任务 → 结果快照', 'Compute task → Snapshot')],
      ],
    },
  ].filter(item => item.key !== 'guideLibrary' || available.value) as Guide[])
  const current = computed(() => modules.value.find(item => item.key === active.value))
  function merge(values: Record<string, string>) {
    for (const [name, value] of Object.entries(values)) {
      if (!name.startsWith('guide') || progress[name] === 'completed') continue
      if (value === 'completed' || value === 'skipped') progress[name] = value
    }
  }
  watch(owner, id => {
    revision++
    active.value = error.value = ''
    available.value = false
    for (const name of Object.keys(progress)) delete progress[name]
    if (!id) return
    const token = revision
    void libraryStatus().then(status => {
      if (token === revision) available.value = status.public
    }).catch(() => { /* The remaining guides work independently. */ })
  }, { immediate: true })
  async function load() {
    const token = revision
    if (!owner.value) return false
    try {
      const data = await request<Defaults>(endpoint)
      if (token !== revision) return false
      merge(data.values)
      return true
    } catch {
      if (token === revision) error.value = bi('无法读取导览进度。', 'Could not load guide progress.')
      return false
    }
  }
  async function finish(value: Progress) {
    const name = active.value
    active.value = ''
    if (!name || !owner.value || progress[name] === 'completed') return
    const token = revision
    progress[name] = value
    try {
      const data = await request<Defaults>(endpoint, 'PATCH', { values: { [name]: value } })
      if (token === revision) merge(data.values)
    } catch {
      if (token === revision) error.value = bi('导览进度仅在本次会话保留。', 'Guide progress is saved for this session only.')
    }
  }
  function open(name: string, replay = true) {
    if (owner.value && !active.value) {
      manual.value = replay
      active.value = name
    }
  }
  return { owner, modules, progress, current, active, manual, error, load, finish, open }
}
export function provideGuides() { provide(key, createGuides()) }
export function useGuides() { return inject(key)! }
