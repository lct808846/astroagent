import { computed, inject, provide, reactive, ref, watch, type InjectionKey } from 'vue'
import { request } from '../api'
import { identityReady, identityUser } from '../identity-state'
import { libraryStatus } from '../api/library'
import { useI18n } from './locale'
import { useProjects } from './projects'

type Progress = 'completed' | 'skipped'
type Defaults = { values: Record<string, string> }
export type GuideStep = {
  text: string
  /** 高亮框选的真实 UI 元素选择器（可多个逗号分隔，取第一个可见项）。 */
  target?: string
  /**
   * 当无法直接框选目标（目标在弹窗/子页面/未渲染区域）时的补充指引：
   * 以虚线箭头从说明卡指向该选择器对应的元素（如存在于 DOM 则指向它，否则隐藏箭头）。
   */
  arrow?: string
  /** 该步骤希望用户执行的动作描述（用于「如何到达」的补充说明）。 */
  hint?: string
  /**
   * 该步骤需要执行的副作用（用于跨路由的连续导览）：
   * 执行完成后自动前进到下一步，并把进度条与说明卡标记为「处理中」。
   */
  action?: 'create-demo-paper'
}
type Guide = {
  key: string
  title: string
  route: RegExp
  selector: string
  intro: string
  /** 供「操作指引」页使用的示意图标识（指向内联 SVG 图元）。 */
  figure: string
  /** 从「操作指引」页重播巡游时，先跳转到该模块入口路径。 */
  startPath: string
  /**
   * 可选：动态解析重播入口路径（例如科研项目需要具体 projectId）。
   * 返回值优先于 startPath 使用；支持返回 Promise。
   */
  resolveStart?: () => string | Promise<string>
  steps: GuideStep[]
}
const endpoint = '/api/v1/workspace-preferences'
const key: InjectionKey<ReturnType<typeof createGuides>> = Symbol('guides')

function createGuides() {
  const { bi } = useI18n()
  const projectsStore = useProjects()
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
      figure: 'agent',
      startPath: '/workbench',
      intro: bi('提出研究目标，跟踪执行过程，决定哪些操作可以继续。', 'Set a goal, follow the research plan and decide which actions may proceed.'),
      steps: [
        { text: bi('先选定一个项目，智能体的执行结果会自动归档到该项目中，方便你统一管理。', 'Pick a project first; the agent files its results there for you to manage.'), target: '.composer-project-trigger' },
        { text: bi('在这里选择本次对话使用的回答模型，切换后当前会话的历史上下文会继续保留。', 'Choose the answering model for this chat; the current context is preserved.'), target: '.model-selector-trigger' },
        { text: bi('在下方输入框描述你的研究目标、数据范围与限制，然后发送。', 'Describe your goal, data scope and limits in the composer, then send.'), target: '.composer' },
      ],
    },
    {
      key: 'guideCatalogs', title: bi('天文数据库', 'Astronomical catalogs'), route: /^\/catalogs(\/|$)/, selector: '.catalog-workspace',
      figure: 'catalogs',
      startPath: '/catalogs',
      intro: bi('先用前 50 行检查筛选条件，再决定是否导出。', 'Check up to 50 rows before exporting your sample.'),
      steps: [
        { text: bi('顶部可在 SQL 查询、跨库查询与交叉匹配三种模式间切换，按你的检索方式选择。', 'Switch between SQL query, sky query and cross-match modes up top.'), target: '.catalog-segmented' },
        { text: bi('也可以直接点进左侧目录里的某张星表，进入星表查询页面查看数据。', 'Or open a catalog from the left directory to browse its rows.'), target: '.catalog-directory' },
        { text: bi('核对单位与取数上限后导出，导出沿用当前筛选条件与行数限制。', 'Verify units and row limit, then export with your current filters.'), target: '.catalog-workspace' },
      ],
    },
    {
      key: 'guideLibrary', title: bi('公共图书馆', 'Shared library'), route: /^\/library(\/|$)/, selector: '.shared-library',
      figure: 'library',
      startPath: '/library',
      intro: bi('按学科和类型查找图书或论文，在线阅读或下载已有格式。', 'Find books and papers by subject and type, then read or download available formats.'),
      steps: [
        { text: bi('在左侧目录按学科与类型筛选馆藏。', 'Filter the collection by subject and type in the directory.'), target: '.library-rail' },
        { text: bi('点开一本图书或论文，可在线阅读或下载已有格式。', 'Open a title to read online or download an available format.'), target: '.library-detail' },
        { text: bi('在详情页可把它加入个人文献库，或移入你的科研项目继续研究。', 'Save it to your personal library, or move it into a research project.'), target: '.library-detail' },
      ],
    },
    {
      key: 'guideLiterature', title: bi('个人文献库', 'Personal library'), route: /^\/literature(\/|$)/, selector: '.literature-workspace',
      figure: 'literature',
      startPath: '/literature',
      intro: bi('在这里整理私人文献、标签和阅读笔记。', 'Organize private publications, tags and reading notes.'),
      steps: [
        { text: bi('点左侧栏右上角的导入按钮，上传原文或按 DOI 检索一条书目。', 'Use the import button at the top-right of the sidebar to add a record.'), target: '.lit-header-import-btn' },
        { text: bi('在右侧详情核对题名、类型与学科分类。', 'Check the title, type and subject in the details panel.'), target: '.lit-detail-pane' },
        { text: bi('在详情中添加标签并保存阅读笔记。', 'Add tags and save notes from the details panel.'), target: '.lit-tag-bar, .lit-detail-pane' },
      ],
    },
    {
      key: 'guidePapers', title: bi('论文协作', 'Collaborative writing'), route: /^\/papers(\/|$)/, selector: '.papers-workspace',
      figure: 'papers',
      startPath: '/papers',
      intro: bi('与合作者编辑手稿，编译并查看结果。', 'Edit manuscripts with collaborators and check the compiled output.'),
      steps: [
        { text: bi('点左侧栏右上角的加号新建一篇论文，可从内置模板创建，或手动导入你自己的 LaTeX 模板。', 'Use the + button at the top-right of the sidebar to create a paper from a built-in template, or import your own LaTeX template.'), target: '.ov-rail-add-btn' },
        { text: bi('论文默认私密保存，之后可按账号邀请导师批阅或合作者共同编辑。', 'Papers are private by default; you can invite advisors or co-authors by account later.'), target: '.ov-dash-main' },
        { text: bi('接下来带你进入一篇预填好内容的演示样例论文，体验真实的编辑界面。', 'Let us open a fully populated demo sample paper so you can see the real editor.'), action: 'create-demo-paper' },
        { text: bi('左侧是文件树与文档大纲，中间编辑 LaTeX 源码，右侧实时预览编译后的 PDF。', 'File tree and outline on the left, LaTeX source in the middle, and a live PDF preview on the right.'), target: '.ov-ide-workspace' },
        { text: bi('点右上角「共享」邀请合作者，按成员分配编辑、审阅或只读权限，支持实时协同。', 'Use the Share button to invite collaborators and assign per-member edit / review / view permissions.'), target: '.ov-header-btn.is-share' },
        { text: bi('点「编译 PDF」固化源码并执行 XeLaTeX 编译，在右侧核对排版与引用是否正确。', 'Compile to freeze the source and run XeLaTeX, then verify layout and references in the PDF.'), target: '.ov-recompile-btn' },
      ],
    },
    {
      key: 'guideImages', title: bi('天文图像库', 'Image library'), route: /^\/images(\/|$)/, selector: '.image-library',
      figure: 'images',
      startPath: '/images',
      intro: bi('按天区查找图像，检查覆盖范围与原始数据。', 'Find images by position and check coverage and original data.'),
      steps: [
        { text: bi('在左侧输入天区中心与搜索半径，检索匹配的图像。', 'Enter the sky center and search radius to find matching images.'), target: '.image-filters' },
        { text: bi('在结果里点开一张图像，查看预览与覆盖范围。', 'Open an image from the results to see its preview and footprint.'), target: '.image-pane-header' },
        { text: bi('打开预览后点「裁切」，在图上拖出你要的范围。', 'In the preview, tap Crop and drag to select your cutout area.'), target: '.image-detail', hint: bi('若库中暂无图像，可先由管理员导入图像数据再演示裁切。', 'If empty, ask an administrator to import image data first.') },
      ],
    },
    {
      key: 'guideProjects', title: bi('科研项目', 'Research projects'), route: /^\/projects\//, selector: '.project-view, .resource-page',
      figure: 'projects',
      startPath: '/workbench',
      resolveStart: async () => {
        await projectsStore.load().catch(() => undefined)
        let first = projectsStore.customProjects[0]
        if (!first) {
          // 没有项目时，自动创建一个演示样例项目，确保指引能稳定落到真实项目页。
          try {
            first = await projectsStore.create(
              bi('演示样例项目', 'Demo Project'),
              bi('用于演示科研项目工作区各项功能的示例项目。', 'A sample project for demoing the project workspace.'),
            )
          } catch {
            return '/workbench'
          }
        }
        return `/projects/${first.id}`
      },
      intro: bi('在项目中管理课题文件、数据表和研究任务。', 'Keep files, tables and research tasks together in a project.'),
      steps: [
        { text: bi('项目页顶部显示课题名称、创建时间与记忆范围；点「新建对话」可在此项目下继续研究。', 'The header shows the project name, creation date and memory scope; start a new chat to continue researching in it.'), target: '.overview-heading' },
        { text: bi('这条导航在「概览、对话、实验、数据、文件、设置」等栏目间切换。', 'This nav switches between overview, chats, experiments, data, files, settings and more.'), target: '.project-section-nav' },
        { text: bi('「最近对话」汇总该项目下的历史对话，可一键继续或回看结论。', 'Recent chats lists this project’s conversations; resume or review them in one click.'), target: '.overview-chats' },
        { text: bi('「项目资源」聚合文件、知识库、数据表、图像与计算任务等成果入口。', 'Project resources groups files, knowledge, tables, images and compute tasks.'), target: '.overview-resources' },
        { text: bi('点进任意资源，在左侧导航切换文件、数据表、图像等类别查看与下载。', 'Open a resource and switch categories (files, tables, images…) from the left nav.'), target: '.resource-page', hint: bi('在「项目资源」中点开「文件」等任一入口即可到达此页。', 'Reach this page from any entry under Project resources.') },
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
  // 从「操作指引」页重播：标记待重播的模块，GuideDialog 消费后强制开启（无视已读状态）。
  const replayKey = ref('')
  function replay(name: string) {
    if (!owner.value) return
    manual.value = true
    replayKey.value = name
  }
  function consumeReplay() {
    const name = replayKey.value
    replayKey.value = ''
    return name
  }
  return { owner, modules, progress, current, active, manual, error, load, finish, open, replay, consumeReplay, replayKey }
}
export function provideGuides() { provide(key, createGuides()) }
export function useGuides() { return inject(key)! }
