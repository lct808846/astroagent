"""Compose services only after the PostgreSQL repository is ready."""

from astroagent.agent_runs import AgentRunService
from astroagent.agent_schedules import AgentScheduleService
from astroagent.artifacts import ArtifactCache
from astroagent.conversation_service import ConversationService
from astroagent.literature_service import LiteratureService
from astroagent.local_model_service import LocalModelService
from astroagent.memory_service import MemoryService
from astroagent.plot_service import PlotService
from astroagent.postgres_knowledge import PostgresKnowledgeService
from astroagent.project_links import ProjectLinks
from astroagent.project_service import ProjectService
from astroagent.rag_service import RagService
from astroagent.sandbox_service import SandboxService
from astroagent.skill_store import SkillStore
from astroagent.table_service import TableService
from astroagent.trace_store import TraceStore
from astroagent.workflow_service import WorkflowService
from astroagent.workspace_files import WorkspaceFileService


def compose(repository, settings):
    service = ConversationService(repository)
    ArtifactCache(service, settings)
    service.projects = ProjectService(service)
    service.workflows = WorkflowService(service)
    service.knowledge = PostgresKnowledgeService(service)
    service.links = ProjectLinks(service)
    service.rag = RagService(service)
    service.plotting = PlotService(service, settings)
    service.tables = TableService(service, settings)
    service.local_titles = LocalModelService(service, settings)
    service.literature = LiteratureService(service)
    service.traces = TraceStore(repository)
    service.skills = SkillStore(repository)
    service.memory = MemoryService(service, settings)
    service.workspace = WorkspaceFileService(service)
    service.sandbox = SandboxService(service, settings)
    service.schedules = AgentScheduleService(service)
    service.runs = AgentRunService(service)
    return service
