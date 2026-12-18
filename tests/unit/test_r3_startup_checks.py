"""Only the two private startup checkpoints; no HTTP request or model."""
from contextlib import closing
import hashlib,os
from pathlib import Path
import sqlite3,tempfile,unittest
from unittest.mock import patch
import agent_bridge
import web_chat as web
from workbench.execution.service_instance import ServiceInstanceLock


class StartupCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()));self.path=self.root/'checkpoints.db'
        agent_bridge.initialize_db(db_path=self.path)
        self.enterContext(patch.object(web,'DB_PATH',self.path))
        self.enterContext(patch.object(web,'COLLAB_SERVICE',None))
        self.enterContext(patch.dict(os.environ,AGENT_R3_SAFE_RETRY='0',AGENT_A4_DEADLINE='0'))

    @unittest.skipUnless(os.name == 'nt', 'Windows fixed local directory')
    def test_git_root_is_scoped_to_a_single_startup(self):
        cwd = self.root.resolve()
        with web.startup_server(0, docs_enabled=False, codex_git_root=str(cwd)) as server:
            self.assertEqual(server.codex_root_status, 'registered')
            policy = web.CODEX_GIT_ROOT
            self.assertEqual(policy.decision(cwd, web.SERVICE_INSTANCE_ID), 'matched')
        self.assertIsNone(web.CODEX_GIT_ROOT)
        with web.startup_server(0, docs_enabled=False) as server:
            self.assertEqual(server.codex_root_status, 'unset')
            self.assertEqual(policy.decision(cwd, web.SERVICE_INSTANCE_ID), 'unverified')
        self.assertIsNone(web.CODEX_GIT_ROOT)

    def test_two_readonly_callbacks_hold_real_lock_before_bind_and_before_cleanup(self):
        order=[];bind=web.ThreadingHTTPServer.server_bind;cleanup=web.initialize_workbench_tables
        def bound(server):order.append('bind');return bind(server)
        def cleaned():order.append('cleanup');return cleanup()
        def check(point,instance):
            order.append(point)
            self.assertTrue(instance.database_path.samefile(self.path));self.assertFalse(instance._file.closed)
            with self.assertRaises(RuntimeError):
                with ServiceInstanceLock(self.path):pass
            return False  # Return value cannot skip or authorize any host stage.
        with patch.object(web.ThreadingHTTPServer,'server_bind',bound),patch.object(web,'initialize_workbench_tables',cleaned):
            with web.startup_server(0,_startup_check=check):pass
        self.assertEqual(order,['before_initialize','bind','after_retry_recovery','cleanup'])

    def test_pre_callback_failure_before_initialization_preserves_database(self):
        before=hashlib.sha256(self.path.read_bytes()).hexdigest()
        def check(point,_instance):
            self.assertEqual(point,'before_initialize');raise ValueError('受控启动前拒绝')
        with patch.object(web.ThreadingHTTPServer,'server_bind') as bind,patch.object(web,'initialize_workbench_tables') as cleanup:
            with self.assertRaisesRegex(ValueError,'受控启动前拒绝'):
                with web.startup_server(0,_startup_check=check):pass
            bind.assert_not_called();cleanup.assert_not_called()
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(),before)
        self.assertIsNone(web.SERVICE_INSTANCE_ID)
        with ServiceInstanceLock(self.path):pass

    def test_post_callback_failure_preserves_pending_message_and_closes_socket(self):
        with closing(sqlite3.connect(self.path)) as db,db:
            mid=db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES ('r3-check','codex','user','','now','pending')").lastrowid
        sockets=[];original=web.ThreadingHTTPServer
        def created(*args,**kwargs):
            server=original(*args,**kwargs);sockets.append(server);return server
        def check(point,_instance):
            if point=='after_retry_recovery':raise ValueError('受控恢复后拒绝')
        with patch.object(web,'ThreadingHTTPServer',created),patch.object(web,'initialize_workbench_tables') as cleanup:
            with self.assertRaisesRegex(ValueError,'受控恢复后拒绝'):
                with web.startup_server(0,_startup_check=check):pass
            cleanup.assert_not_called()
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT status FROM workbench_messages WHERE id=?',(mid,)).fetchone()[0],'pending')
        self.assertEqual(sockets[0].socket.fileno(),-1)
        self.assertIsNone(web.CODEX_GIT_ROOT)
        self.assertIsNone(web.SERVICE_INSTANCE_ID)
        with ServiceInstanceLock(self.path):pass
