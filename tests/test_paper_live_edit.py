import asyncio
import base64
from uuid import uuid4

import pytest

from astroagent.errors import ServiceError
from astroagent.paper_collab_hub import PaperCollabHub, _load_pycrdt


def test_paper_document_cache_and_eviction_follow_room_namespace():
    async def run():
        first, second, file_id = uuid4(), uuid4(), uuid4()
        hub = PaperCollabHub(None)
        first_doc, second_doc = object(), object()
        hub._docs[(first, file_id)] = first_doc
        hub._docs[(second, file_id)] = second_doc

        assert await hub._ensure_file_doc(first, file_id) is first_doc
        assert await hub._ensure_file_doc(second, file_id) is second_doc
        hub.evict_file(first, file_id)
        assert (first, file_id) not in hub._docs
        assert await hub._ensure_file_doc(second, file_id) is second_doc

    asyncio.run(run())


@pytest.mark.parametrize("fail", [True, False])
def test_paper_live_edit_only_changes_shared_state_after_commit(fail):
    class Store:
        def check_member_role(self, paper_id, user_id):
            return "editor", True

        def load_file_yjs_state(self, paper_id, file_id):
            return {"yjs_state": baseline, "yjs_seq": 8, "updates": []}

        def persist_yjs_update(self, paper_id, file_id, actor_id, **kwargs):
            assert kwargs["expected_seq"] == 8
            assert kwargs["write_user"] == {"id": actor_id}
            assert kwargs["text_content"] == "before after"
            if fail:
                raise ServiceError(413, "paper_file_too_large", "Not saved")
            return 9, "digest"

    class Connection:
        user_id = "test-editor"

        def __init__(self):
            self.messages = []

        async def send_json_safe(self, payload):
            self.messages.append(payload)
            return True

    pycrdt = _load_pycrdt()
    client = pycrdt.Doc()
    client_text = client.get("content", type=pycrdt.Text)
    client_text += "before"
    baseline = client.get_update()
    before_vector = client.get_state()
    client_text += " after"
    update = base64.b64encode(client.get_update(before_vector)).decode("ascii")

    async def run():
        paper_id, file_id = uuid4(), uuid4()
        hub = PaperCollabHub(Store())
        editor = Connection()
        peer = Connection()
        peer.active_file_id = file_id
        hub._rooms[paper_id] = {editor, peer}
        state = await hub._ensure_file_doc(paper_id, file_id)
        await hub.handle_yjs_update(paper_id, editor, file_id, update, "test-ack")

        if fail:
            assert str(state.ytext) == "before"
            assert state.seq == 8
            assert state.updates_since_compact == 0
            assert editor.messages[0]["code"] == "paper_file_too_large"
            assert not peer.messages
        else:
            assert str(state.ytext) == "before after"
            assert state.seq == 9
            assert editor.messages[0]["type"] == "save_ack"
            assert peer.messages[0]["type"] == "yjs_update"

    asyncio.run(run())
