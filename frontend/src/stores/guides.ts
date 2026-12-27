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
  /** Highlight the first visible matching element, or use the textual fallback. */
  target?: string
  hint?: string
  /** Only reveals an existing UI panel; never creates or modifies resources. */
  prepare?: 'open-canvas'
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
  group: 'start' | 'data' | 'writing'
  manualOnly?: boolean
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
      figure: 'agent', group: 'start', startPath: '/workbench',
      intro: bi('从一个自然语言问题开始，让智能体协助检索、分析和生成成果。', 'Start with a question and let the agent search, analyze and create research outputs.'),
      steps: [
        { text: bi('在输入框直接描述目标，例如「数据库里有哪些星表？」或「制作一份双星团研究 PPT」。也可选择下方示例。', 'Describe your goal, such as “Which catalogs are available?” or “Create slides about binary clusters.” You can also choose an example below.'), target: '#question' },
        { text: bi('新建会话时可选择个人空间或已有项目，按需切换模型、上传文件或引用资料。', 'Choose personal space or an existing project for a new chat; switch models, attach files or reference materials as needed.'), target: '.composer-bottom' },
        { text: bi('智能体自动选择所需工具并展示实际进展。执行期间可以补充要求；停止后，如支持续跑，可从中断处继续。', 'The agent selects tools and shows real progress. Add instructions during a run, or continue a stopped task when supported.'), target: '.composer-steer-btn, .composer-stop, .composer-resume, .composer' },
        { text: bi('完成后直接阅读回答、打开生成的文档或图表，并在科研画布查看文件和检索来源。', 'Read the answer, open generated documents or figures, and inspect files and sources in Research Canvas.'), target: '.results-toggle, .research-canvas-panel' },
      ],
    },
    {
      key: 'guideCanvas', title: bi('科研画布', 'Research Canvas'), route: /^\/(workbench|conversations)(\/|$)/, selector: '.conversation-layout',
      figure: 'canvas', group: 'start', manualOnly: true, startPath: '/workbench',
      intro: bi('集中查看生成成果、会话附件和科研证据。', 'Inspect generated outputs, chat attachments and research evidence in one place.'),
      steps: [
        { text: bi('点工作台右上角的图标打开科研画布，或点击回答中的成果卡片。', 'Open Research Canvas from the top-right icon or select an output card in an answer.'), target: '.results-toggle, .research-canvas-panel' },
        { text: bi('「预览」查看生成的图表和文档；「文件」区分生成成果与上传附件，点击具体文件再查看。', 'Preview generated figures and documents; Files separates generated outputs from uploaded attachments. Select a file to inspect it.'), target: '.canvas-dock-wrap, .research-canvas-panel', prepare: 'open-canvas' },
        { text: bi('「来源」查看星表、文献或网页的真实检索记录；必要时点开详细数据。', 'Sources shows actual catalog, literature and web retrieval records. Open a source for its details.'), target: '.canvas-dock [role=tab]:last-child', hint: bi('新会话暂无成果时，画布会保持空白状态，已有会话才会显示对应内容。', 'A new chat has no outputs yet; results appear for chats containing them.') },
      ],
    },
    {
      key: 'guideProjects', title: bi('科研项目', 'Research projects'), route: /^\/projects\//, selector: '.project-view, .resource-page',
      figure: 'projects', group: 'start', startPath: '/workbench',
      resolveStart: async () => {
        await projectsStore.load().catch(() => undefined)
        const first = projectsStore.customProjects[0]
        return first ? `/projects/${first.id}` : '/workbench'
      },
      intro: bi('按课题组织会话、文献、数据与科研成果。', 'Organize conversations, literature, data and outputs by research topic.'),
      steps: [
        { text: bi('在工作台左侧新建或打开项目。新建会话时选择所属项目，普通会话也可留在个人空间。', 'Create or open a project from the workbench sidebar. Choose a project for new chats, or keep them in personal space.'), target: '.sidebar-projects-add, .sidebar-projects, .history-toggle' },
        { text: bi('项目页可切换概览、对话、资料与数据、实验与成果及设置。', 'Use Overview, Chats, Data, Results and Settings in the project workspace.'), target: '.project-section-nav', hint: bi('如果尚未创建项目，可结束导览后在左侧新建。', 'If you have no projects yet, create one from the sidebar after the tour.') },
        { text: bi('从最近对话继续研究，从项目资源查看保存的文件、数据表、图像或计算成果。', 'Resume recent chats or inspect saved files, tables, images and computation results in project resources.'), target: '.overview-resources, .overview-chats, .resource-page' },
      ],
    },
    {
      key: 'guideCatalogs', title: bi('天文数据库', 'Astronomical catalogs'), route: /^\/catalogs(\/|$)/, selector: '.catalog-workspace',
      figure: 'catalogs', group: 'data', startPath: '/catalogs',
      intro: bi('查找星表、按天区检索、筛选和交叉匹配数据。', 'Find catalogs, search the sky, filter rows and cross-match data.'),
      steps: [
        { text: bi('浏览左侧星表目录，或在全库页面输入天体名称、坐标和搜索半径来查找相应星表。', 'Browse the catalog directory or search all catalogs by object name, coordinates and radius.'), target: '.catalog-sky-search-bar, .catalog-directory, .catalog-overview-card' },
        { text: bi('打开星表查看列名、单位和数据预览；使用 SQL 查询、跨库查询或交叉匹配完成分析。', 'Open a catalog to inspect columns, units and sample rows; use SQL, sky queries or cross-matching for analysis.'), target: '.catalog-segmented, .catalog-pane-context' },
        { text: bi('查询 Gaia 时默认使用 DR4；需要 DR3 时明确指定。导出或保存前核对筛选条件、版本和单位。', 'Gaia queries default to DR4; explicitly request DR3 when needed. Verify filters, release and units before exporting or saving.'), target: '.catalog-actions, .catalog-meta-pills', hint: bi('先打开星表或查询结果，再核对版本和筛选条件。', 'Open a catalog or query result to verify its release and filters.') },
      ],
    },
    {
      key: 'guideImages', title: bi('天文图像库', 'Image library'), route: /^\/images(\/|$)/, selector: '.image-library',
      figure: 'images', group: 'data', startPath: '/images',
      intro: bi('按天区和筛选条件检索图像，查看原始资料并裁切。', 'Search images by sky region and filters, inspect original data and create cutouts.'),
      steps: [
        { text: bi('输入天体或天区坐标、半径，并按需设置图像筛选条件。', 'Enter an object or sky coordinates and radius; apply image filters as needed.'), target: '.image-filter-form, .image-mobile-search, .image-mobile-filter-toggle' },
        { text: bi('从结果中打开图像，查看预览、覆盖范围与原始数据。', 'Open an image from results to inspect its preview, footprint and original data.'), target: '.image-card', hint: bi('有匹配图像时，可从结果卡片打开。', 'Open an image from matching result cards when available.') },
        { text: bi('在图像详情选择「裁切」，自由拖出区域并调整四角，再保存所需范围。', 'Choose Crop in the image detail; drag a region, adjust its corners and save the desired area.'), target: '.image-detail-actions [aria-controls=image-cutout-panel]', hint: bi('需要先打开一张支持裁切的图像。', 'First open an image that supports cutouts.') },
      ],
    },
    {
      key: 'guideExtensions', title: bi('扩展数据库', 'Extension databases'), route: /^\/extensions(\/|$)/, selector: '.extensions',
      figure: 'extensions', group: 'data', manualOnly: true, startPath: '/extensions',
      intro: bi('了解天文之外的学科数据库入口与开放状态。', 'Explore entry points and availability of databases beyond astronomy.'),
      steps: [
        { text: bi('此页展示低空、生态与医学数据入口，目前尚未开放实际查询。', 'This page lists low-altitude, ecological and medical data modules, which are not yet open for queries.'), target: '.extensions > div' },
        { text: bi('点击模块可查看开放状态；未开放的数据库不会提供真实数据。', 'Select a module to check availability. Unavailable databases do not provide real data.'), target: '.extensions .ui-card' },
      ],
    },
    {
      key: 'guideLiterature', title: bi('个人文献库', 'Personal library'), route: /^\/literature(\/|$)/, selector: '.literature-workspace',
      figure: 'literature', group: 'writing', startPath: '/literature',
      intro: bi('导入、分类、阅读文献，整理标签和研究笔记。', 'Import, organize and read papers with tags and research notes.'),
      steps: [
        { text: bi('使用导入按钮上传原文，或通过可用的书目检索添加文献。', 'Use Import to upload full text or add a publication through available bibliographic search.'), target: '.lit-header-import-btn' },
        { text: bi('选择文献查看题名、作者、来源与原文；打开 PDF 可进入专注阅读。', 'Choose a publication to inspect its title, authors, source and full text; open a PDF for focused reading.'), target: '.lit-detail-content .lit-paper-heading, .literature-workspace .lit-row, .library-overview .reading-entry', hint: bi('导入文献后即可查看详情。', 'Import a publication to view its details.') },
        { text: bi('在详情或阅读界面管理标签、记录笔记，按需将文献加入科研项目。', 'Manage tags and notes in the details or reader, and add papers to research projects as needed.'), target: '.lit-notebook', hint: bi('打开一篇文献后，才会显示笔记和标签。', 'Open a publication to see its notes and tags.') },
      ],
    },
    {
      key: 'guideLibrary', title: bi('公共图书馆', 'Public library'), route: /^\/library(\/|$)/, selector: '.shared-library',
      figure: 'library', group: 'writing', startPath: '/library',
      intro: bi('浏览共享图书和论文，阅读或收藏可用馆藏。', 'Browse shared books and papers, read them or save available titles.'),
      steps: [
        { text: bi('从个人文献库切换到公共图书馆，按题名、学科和类型筛选馆藏。', 'Switch from the personal library to the public library; filter by title, subject and type.'), target: '.library-rail .lit-filters' },
        { text: bi('打开书目查看作者、出版信息和原文，选择可用文件在线阅读。', 'Open a record to inspect authors, publication details and full text, then select an available file to read.'), target: '.library-record-files, .library-row, .library-overview .reading-entry', hint: bi('有馆藏记录时，选择一条书目查看详情。', 'Select a catalog record when available to view its details.') },
        { text: bi('按需加入个人文献库或移入科研项目，方便后续阅读和研究。', 'Save a title to your personal library or move it to a research project for further reading.'), target: '.library-record-collection', hint: bi('打开可用馆藏的详情页后，可进行收藏。', 'Open an available title to find its collection actions.') },
      ],
    },
    {
      key: 'guidePapers', title: bi('论文协作', 'Collaborative writing'), route: /^\/papers(\/|$)/, selector: '.papers-workspace',
      figure: 'papers', group: 'writing', startPath: '/papers',
      intro: bi('创建 LaTeX 论文，编辑、编译并与合作者共同写作。', 'Create LaTeX papers, edit, compile and collaborate with others.'),
      steps: [
        { text: bi('通过左侧加号使用内置模板创建论文，或导入自己的 LaTeX 模板。也可打开已有论文。', 'Use the plus button to create a paper from a built-in template or import your own LaTeX template. You can also open an existing paper.'), target: '.ov-rail-add-btn, .ov-dash-main' },
        { text: bi('进入编辑器后，左侧是文件树与大纲，中间编辑源码，右侧查看编译后的 PDF。', 'In the editor, the file tree and outline are on the left, source in the middle, and compiled PDF on the right.'), target: '.ov-ide-workspace', hint: bi('导览不会自动创建样例论文；可在结束后打开自己的论文体验。', 'The tour creates no sample papers. Open your own paper after the tour to try the editor.') },
        { text: bi('点击「编译 PDF」检查排版和引用；使用「共享」邀请导师或合作者，并分配相应权限。', 'Compile PDF to check layout and references; Share invites advisors or collaborators with appropriate permissions.'), target: '.ov-recompile-btn, .ov-header-btn.is-share', hint: bi('这些按钮在论文编辑器中显示。', 'These controls appear in the paper editor.') },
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
