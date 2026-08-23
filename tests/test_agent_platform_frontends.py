from uuid import UUID

from cas_hosting_adapter.agent_platform_backend import AgentPlatformBackend
from cas_hosting_adapter.control_client import ControlClient
from cas_hosting_adapter.in_memory_chat_store import InMemoryChatStore
from cas_hosting_adapter.models import ChatEvent
from example.chat.service import ChatService
from example.slackbot_frontend.handler import SlackMessageHandler
from example.slackbot_frontend.store import InMemorySlackThreadSessionStore, SlackThreadKey
from example.streamlit_frontend.app import ChatViewModel


class EventingQueryClient:
    """Agent Platform double that emits the durable events a runtime would save."""

    def __init__(self, store: InMemoryChatStore) -> None:
        self.store = store
        self.states: dict[str, dict[str, str]] = {}

    def start_query(self, *, agent_resource, payload, idempotency_key):
        run_id = UUID(payload["run_id"])
        name = f"queries/{idempotency_key}"
        self.store.append_event(
            ChatEvent(
                id="agent-progress",
                run_id=run_id,
                sequence=1,
                type="progress",
                payload={"content": "ツールを実行中"},
            )
        )
        self.store.append_event(
            ChatEvent(
                id="agent-final",
                run_id=run_id,
                sequence=2,
                type="final",
                payload={"output": "Agent Platform の回答"},
            )
        )
        self.store.append_event(
            ChatEvent(
                id="agent-terminal",
                run_id=run_id,
                sequence=3,
                type="terminal",
                payload={"state": "completed"},
            )
        )
        self.states[name] = {"state": "SUCCEEDED"}
        return {"name": name}

    def find_query(self, *, agent_resource, idempotency_key):
        return None

    def get_query(self, *, name):
        return self.states[name]

    def cancel_query(self, *, name):
        self.states[name] = {"state": "CANCELLED"}
        return self.states[name]


def make_agent_platform_service() -> tuple[ChatService, InMemoryChatStore]:
    store = InMemoryChatStore()
    backend = AgentPlatformBackend(
        EventingQueryClient(store),
        agent_resource="projects/p/locations/r/reasoningEngines/agent",
    )
    return ChatService(ControlClient(store, backend), "frontend-user"), store


class QueryClient:
    def __init__(self) -> None:
        self.states: dict[str, dict[str, str]] = {}

    def start_query(self, *, agent_resource, payload, idempotency_key):
        name = f"queries/{idempotency_key}"
        self.states[name] = {"state": "RUNNING"}
        return {"name": name}

    def find_query(self, *, agent_resource, idempotency_key):
        return None

    def get_query(self, *, name):
        return self.states[name]

    def cancel_query(self, *, name):
        self.states[name] = {"state": "CANCELLED"}
        return self.states[name]


def test_common_chat_service_starts_and_cancels_agent_platform_without_provider_types() -> None:
    backend = AgentPlatformBackend(
        QueryClient(), agent_resource="projects/p/locations/r/reasoningEngines/agent"
    )
    client = ControlClient(InMemoryChatStore(), backend)
    service = ChatService(client, "frontend-user")
    started = service.start("hello", idempotency_key="frontend-run")
    assert started.run.execution is not None
    assert started.run.execution.backend == "agent_platform"
    cancelled = client.cancel(started.run_id)
    assert cancelled.state.value == "cancelled"


def test_agent_platform_run_id_is_the_frontend_identity_boundary() -> None:
    run_id = UUID("00000000-0000-4000-8000-000000000001")
    request = {"contract_version": "1", "run_id": str(run_id)}
    assert "prompt" not in request
    assert "session_id" not in request


def test_streamlit_view_receives_progress_and_terminal_events_from_agent_platform() -> None:
    service, _store = make_agent_platform_service()
    view = ChatViewModel(service)
    started = view.start_new_session("hello", "streamlit-run")

    events = list(view.stream(started.run))

    assert [event.type for event in events] == ["user", "progress", "final", "terminal"]
    assert events[-2].content == "Agent Platform の回答"
    assert events[-1].payload["state"] == "completed"


class DirectExecutor:
    def submit(self, function, *args):
        function(*args)


class FakeSlackClient:
    def __init__(self) -> None:
        self.posts: list[dict[str, str]] = []
        self.updates: list[dict[str, str]] = []

    def chat_postMessage(self, **kwargs):
        self.posts.append(kwargs)
        return {"channel": kwargs["channel"], "ts": "response-ts"}

    def chat_update(self, **kwargs):
        self.updates.append(kwargs)
        return kwargs


def test_slack_tracks_agent_platform_events_after_ack_and_posts_terminal_result() -> None:
    service, _store = make_agent_platform_service()
    client = FakeSlackClient()
    handler = SlackMessageHandler(
        lambda _user_id: service,
        InMemorySlackThreadSessionStore(),
        bot_user_id="B-bot",
        update_interval=0,
        executor=DirectExecutor(),
    )
    acknowledged: list[bool] = []
    key = SlackThreadKey("T-team", "C-channel", "1.0")

    handler.handle(
        {
            "user": "U-user",
            "text": "hello",
            "channel": key.channel_id,
            "ts": key.thread_ts,
            "event_id": "Ev-agent-platform",
        },
        lambda: acknowledged.append(True),
        client,
        team_id=key.team_id,
    )

    assert acknowledged == [True]
    assert any("実行終了: completed" in update["text"] for update in client.updates)
    assert any("最終結果:\nAgent Platform の回答" in post["text"] for post in client.posts)
