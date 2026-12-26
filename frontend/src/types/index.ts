import type { components } from './generated'
export type ChatAttachment = components['schemas']['ChatAttachment']
export type ChatModelOption = components['schemas']['ChatModelOption']
export type ChatModelCatalog = components['schemas']['ChatModelCatalog']
export type Conversation = components['schemas']['Conversation']
export type ArchivedConversation = components['schemas']['ArchivedConversation']
export type ConversationDetail = components['schemas']['ConversationDetail']
export type ConversationBundle = components['schemas']['ConversationBundle']
export type ResourceRef = components['schemas']['ResourceRef']
export type KnowledgeCitation = components['schemas']['KnowledgeCitation']
export type Turn = components['schemas']['Turn']
export type ChatResponse = components['schemas']['ChatResponse']
export type NBodyProposalResult = components['schemas']['NBodyProposalResult']
export type PlotProposalResult = components['schemas']['PlotProposalResult']
export type PaperWorkbenchCard = components['schemas']['PaperWorkbenchCard']
export type ChatToolMode = 'auto' | 'plot' | 'compute'
export type ArtifactInfo = components['schemas']['ArtifactInfo']
export type PlotSpec = components['schemas']['PlotSpec']
export type Manifest = components['schemas']['ExportManifest']
export type Source = components['schemas']['Source']
export type Project = components['schemas']['Project']
export type ProjectDetail = components['schemas']['ProjectDetail']
export type ProjectCreate = components['schemas']['ProjectCreate']
export type ProjectSummary = components['schemas']['ProjectSummary']
export type MovePreviewResponse = components['schemas']['MovePreviewResponse']
export type ProjectDeletePreview = components['schemas']['ProjectDeletePreview']
export type ProjectExportManifest = components['schemas']['ProjectExportManifest']
export type ProjectExperimentsResponse = components['schemas']['ProjectExperimentsResponse']
export type Snapshot = components['schemas']['Snapshot']
export type Comparison = components['schemas']['Comparison']
export type Rerun = components['schemas']['Rerun']
export type RerunRequest = components['schemas']['RerunRequest']
export type DocumentUpload = components['schemas']['DocumentUpload']
export type DocumentDetail = components['schemas']['DocumentDetail']
export type DocumentResult = components['schemas']['DocumentResult']
export type DocumentVersion = components['schemas']['DocumentVersion']
export type KnowledgeDocument = components['schemas']['KnowledgeDocument']
export type KnowledgeOperation = components['schemas']['KnowledgeOperation']

export type SetupStatus = components['schemas']['SetupStatus']
export type LiteratureSourceRef = components['schemas']['LiteratureSourceRef']
export type LiteratureItem = components['schemas']['LiteratureItem']
export type LiteratureListResponse = components['schemas']['LiteratureListResponse']
export type LiteratureStatusResponse = components['schemas']['LiteratureStatusResponse']
export type LiteratureManualAddRequest = components['schemas']['LiteratureManualAddRequest']
export type LiteratureUpdateRequest = components['schemas']['LiteratureUpdateRequest']
export type LiteratureTranslateRequest = components['schemas']['LiteratureTranslateRequest']
export type LiteratureTranslateResponse = components['schemas']['LiteratureTranslateResponse']
export type LiteratureSaveReceiptItem = components['schemas']['LiteratureSaveReceiptItem']
export type LiteratureSaveReceipt = components['schemas']['LiteratureSaveReceipt']
export type LiteratureImportCandidate = components['schemas']['LiteratureImportCandidate']
export type LiteratureFieldConflict = components['schemas']['LiteratureFieldConflict']
export type LiteratureDuplicateMatch = components['schemas']['LiteratureDuplicateMatch']
export type LiteratureImportPreviewRequest = components['schemas']['LiteratureImportPreviewRequest']
export type LiteratureImportPreviewResponse = components['schemas']['LiteratureImportPreviewResponse']
export type LiteratureImportConfirmRequest = components['schemas']['LiteratureImportConfirmRequest']
export type LiteratureBatchPreviewRequest = components['schemas']['LiteratureBatchPreviewRequest']
export type LiteratureBatchPreviewEntry = components['schemas']['LiteratureBatchPreviewEntry']
export type LiteratureBatchPreviewResponse = components['schemas']['LiteratureBatchPreviewResponse']
export type LiteratureBatchConfirmItem = components['schemas']['LiteratureBatchConfirmItem']
export type LiteratureBatchConfirmRequest = components['schemas']['LiteratureBatchConfirmRequest']
export type LiteratureExportRequest = components['schemas']['LiteratureExportRequest']
export type LiteraturePushToPaperRequest = components['schemas']['LiteraturePushToPaperRequest']
export type LiteraturePushToPaperResponse = components['schemas']['LiteraturePushToPaperResponse']
export type ZoteroConnectionStatus = components['schemas']['ZoteroConnectionStatus']
export type ZoteroConnectionPutRequest = components['schemas']['ZoteroConnectionPutRequest']
export type ZoteroCollectionInfo = components['schemas']['ZoteroCollectionInfo']
export type ZoteroCollectionsResponse = components['schemas']['ZoteroCollectionsResponse']
export type ZoteroSyncPreviewRequest = components['schemas']['ZoteroSyncPreviewRequest']
export type ZoteroSyncPreviewEntry = components['schemas']['ZoteroSyncPreviewEntry']
export type ZoteroSyncPreviewResponse = components['schemas']['ZoteroSyncPreviewResponse']
export type ZoteroSyncConfirmRequest = components['schemas']['ZoteroSyncConfirmRequest']
export type LiteratureRelationPaper = components['schemas']['LiteratureRelationPaper']
export type LiteratureRelationsResponse = components['schemas']['LiteratureRelationsResponse']
export type LiteratureRelationSaveRequest = components['schemas']['LiteratureRelationSaveRequest']
export type LinkedLiteratureSummary = components['schemas']['LinkedLiteratureSummary']
export type LiteratureKnowledgeLinkItem = components['schemas']['LiteratureKnowledgeLinkItem']
export type LiteratureKnowledgeLinksResponse = components['schemas']['LiteratureKnowledgeLinksResponse']
export type LiteratureFetchArxivPdfRequest = components['schemas']['LiteratureFetchArxivPdfRequest']
export type LiteratureAttachPdfResponse = components['schemas']['LiteratureAttachPdfResponse']
export type PaperSynctexBox = components['schemas']['PaperSynctexBox']
export type PaperSynctexForwardResponse = components['schemas']['PaperSynctexForwardResponse']
export type PaperSynctexInverseResponse = components['schemas']['PaperSynctexInverseResponse']
export type ModelUsageSummary = components['schemas']['ModelUsageSummary']
export type RunSpan = components['schemas']['RunSpan']
export type RunTrace = components['schemas']['RunTrace']
export type ComputeTiming = components['schemas']['ComputeTiming']
export type SessionInfo = components['schemas']['SessionInfo']
export type RevokeOthersResponse = components['schemas']['RevokeOthersResponse']
export type SkillMetadataSummary = components['schemas']['SkillMetadataSummary']
export type SkillPreferences = components['schemas']['SkillPreferences']
export type SkillResolution = components['schemas']['SkillResolution']
export type SkillsCatalogResponse = components['schemas']['SkillsCatalogResponse']
export type ExternalToolPreview = components['schemas']['ExternalToolPreview']
export type ToolCatalogItem = components['schemas']['ToolCatalogItem']
export type UserToolCatalogResponse = components['schemas']['UserToolCatalogResponse']
export type ExternalMcpProposal = components['schemas']['ExternalMcpProposal']
export type ExternalMcpResult = components['schemas']['ExternalMcpResult']
export type ExternalMcpConfirmationRecord = components['schemas']['ExternalMcpConfirmationRecord']
export type ExternalMcpConfirmRequest = components['schemas']['ExternalMcpConfirmRequest']
export type DiscoveredExternalTool = components['schemas']['DiscoveredExternalTool']
export type ExternalMcpServerStatus = components['schemas']['ExternalMcpServerStatus']
export type AdminMcpServersResponse = components['schemas']['AdminMcpServersResponse']
export type MemoryPreferences = components['schemas']['MemoryPreferences']
export type MemoryPreferencesUpdate = components['schemas']['MemoryPreferencesUpdate']
export type MemorySource = components['schemas']['MemorySource']
export type MemoryItem = components['schemas']['MemoryItem']
export type ManualMemoryCreateRequest = components['schemas']['ManualMemoryCreateRequest']
export type MemorySaveReceipt = components['schemas']['MemorySaveReceipt']
export type MemoryHistoryRef = components['schemas']['MemoryHistoryRef']
export type MemoryContextTrace = components['schemas']['MemoryContextTrace']
export type MemorySummarySection = components['schemas']['MemorySummarySection']
export type MemorySummaryOverview = components['schemas']['MemorySummaryOverview']
export type TableColumnMeta = components['schemas']['TableColumnMeta']
export type TableHduInfo = components['schemas']['TableHduInfo']
export type TableInspectResponse = components['schemas']['TableInspectResponse']
export type AnalysisDataset = components['schemas']['AnalysisDataset']
export type TablePreviewResponse = components['schemas']['TablePreviewResponse']
export type TableImportGaiaRequest = components['schemas']['TableImportGaiaRequest']
export type TableImportVizierTurnRequest = components['schemas']['TableImportVizierTurnRequest']
export type VizierPreset = components['schemas']['VizierPreset']
export type VizierQueryHttpRequest = components['schemas']['VizierQueryHttpRequest']
export type VizierQueryHttpResponse = components['schemas']['VizierQueryHttpResponse']
export type VizierQueryResult = components['schemas']['VizierQueryResult']
export type AnalysisRunRecord = components['schemas']['AnalysisRunRecord']
export type AnalysisRunResponse = components['schemas']['AnalysisRunResponse']
export type ProjectTablesPage = components['schemas']['ProjectTablesPage']
export type TableRetainRequest = components['schemas']['TableRetainRequest']
export type TableBackfillResponse = components['schemas']['TableBackfillResponse']
export type SendToPlotResponse = components['schemas']['SendToPlotResponse']
export type TableAnalysisProposalResult = components['schemas']['TableAnalysisProposalResult']
export type ExploreChartMode = '3d_scatter' | '3d_trajectory' | '2d_scatter' | '2d_line' | '2d_hist'
export type ExploreFilterSpec = components['schemas']['ExploreFilterSpec']
export type TableExploreRequest = components['schemas']['TableExploreRequest']
export type TableExploreExportRequest = components['schemas']['TableExploreExportRequest']
export type TableExploreResponse = components['schemas']['TableExploreResponse']
export type ExploreColumnStat = components['schemas']['ExploreColumnStat']
export type ExploreGroupStat = components['schemas']['ExploreGroupStat']
export type ExploreNumericFacet = components['schemas']['ExploreNumericFacet']
export type ExploreCategoryFacet = components['schemas']['ExploreCategoryFacet']
export type ExplorePlotPayload = components['schemas']['ExplorePlotPayload']
export type ExploreProvenance = components['schemas']['ExploreProvenance']
export type ApplicationStatusResponse = components['schemas']['ApplicationStatusResponse']
export type RegistrationApplicationItem = components['schemas']['RegistrationApplicationItem']
export type RegistrationReviewResponse = components['schemas']['RegistrationReviewResponse']

export type AgentMode = 'chat' | 'research' | 'agent' | 'plan'
export type AgentRunState =
  | 'queued'
  | 'planning'
  | 'running'
  | 'verifying'
  | 'waiting_input'
  | 'waiting_approval'
  | 'waiting_job'
  | 'pausing'
  | 'paused'
  | 'cancelling'
  | 'cancelled'
  | 'succeeded'
  | 'partial'
  | 'failed'
export type AgentStepKind = 'plan' | 'tool' | 'model' | 'file' | 'sandbox' | 'compute' | 'approval' | 'verify' | 'report'
export type AgentStepStatus = 'pending' | 'running' | 'waiting_approval' | 'waiting_job' | 'completed' | 'failed' | 'skipped' | 'cancelled' | 'stale'
export type AgentEventType =
  | 'plan.updated'
  | 'step.started'
  | 'step.progress'
  | 'step.completed'
  | 'step.failed'
  | 'approval.requested'
  | 'approval.resolved'
  | 'artifact.created'
  | 'artifact.changed'
  | 'message.note'
  | 'message.delta'
  | 'message.reset'
  | 'run.state'
  | 'run.finished'
export type AgentControlAction = 'supplement' | 'revise' | 'resume' | 'cancel' | 'retry' | 'mark_read' | 'approve_plan'
export type DiffStats = components['schemas']['DiffStats']
export type AgentRunArtifact = components['schemas']['AgentRunArtifact']
export type AgentStepAttempt = components['schemas']['AgentStepAttempt']
export type AgentStep = components['schemas']['AgentStep']
export type AgentEvent = components['schemas']['AgentEvent']
export type AgentApprovalRecord = components['schemas']['AgentApprovalRecord']
export type AgentPlanSnapshot = components['schemas']['AgentPlanSnapshot']
export type AgentRunSummary = components['schemas']['AgentRunSummary']
export type AgentRunSnapshot = components['schemas']['AgentRunSnapshot']
export type AgentRunCreateRequest = components['schemas']['AgentRunCreateRequest']
export type AgentRunControlRequest = components['schemas']['AgentRunControlRequest']
export type AgentRunControlResponse = components['schemas']['AgentRunControlResponse']
export type LegacyTurnTimeline = components['schemas']['LegacyTurnTimeline']
export type ConversationTimelineResponse = components['schemas']['ConversationTimelineResponse']
export type FrozenSettingEntry = components['schemas']['FrozenSettingEntry']
export type AgentBudgetSummary = components['schemas']['AgentBudgetSummary']
export type AgentApprovalDecisionRequest = components['schemas']['AgentApprovalDecisionRequest']
export type AgentApprovalDecisionResponse = components['schemas']['AgentApprovalDecisionResponse']
