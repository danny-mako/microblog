#!/usr/bin/env python
from datetime import datetime, timezone, timedelta
import json
import unittest
from unittest.mock import patch, MagicMock
from app import create_app, db
from app.models import (User, Post, Message, Notification, Task,
                        load_user)
from config import Config


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = 'sqlite://'
    ELASTICSEARCH_URL = None
    SERVER_NAME = 'localhost'


class UserModelCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestConfig)
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.app_context.pop()

    def test_password_hashing(self):
        u = User(username='susan', email='susan@example.com')
        u.set_password('cat')
        self.assertFalse(u.check_password('dog'))
        self.assertTrue(u.check_password('cat'))

    def test_avatar(self):
        u = User(username='john', email='john@example.com')
        self.assertEqual(u.avatar(128), ('https://www.gravatar.com/avatar/'
                                         'd4c74594d841139328695756648b6bd6'
                                         '?d=identicon&s=128'))

    def test_follow(self):
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        db.session.add(u1)
        db.session.add(u2)
        db.session.commit()
        following = db.session.scalars(u1.following.select()).all()
        followers = db.session.scalars(u2.followers.select()).all()
        self.assertEqual(following, [])
        self.assertEqual(followers, [])

        u1.follow(u2)
        db.session.commit()
        self.assertTrue(u1.is_following(u2))
        self.assertEqual(u1.following_count(), 1)
        self.assertEqual(u2.followers_count(), 1)
        u1_following = db.session.scalars(u1.following.select()).all()
        u2_followers = db.session.scalars(u2.followers.select()).all()
        self.assertEqual(u1_following[0].username, 'susan')
        self.assertEqual(u2_followers[0].username, 'john')

        u1.unfollow(u2)
        db.session.commit()
        self.assertFalse(u1.is_following(u2))
        self.assertEqual(u1.following_count(), 0)
        self.assertEqual(u2.followers_count(), 0)

    def test_follow_posts(self):
        # create four users
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        u3 = User(username='mary', email='mary@example.com')
        u4 = User(username='david', email='david@example.com')
        db.session.add_all([u1, u2, u3, u4])

        # create four posts
        now = datetime.now(timezone.utc)
        p1 = Post(body="post from john", author=u1,
                  timestamp=now + timedelta(seconds=1))
        p2 = Post(body="post from susan", author=u2,
                  timestamp=now + timedelta(seconds=4))
        p3 = Post(body="post from mary", author=u3,
                  timestamp=now + timedelta(seconds=3))
        p4 = Post(body="post from david", author=u4,
                  timestamp=now + timedelta(seconds=2))
        db.session.add_all([p1, p2, p3, p4])
        db.session.commit()

        # setup the followers
        u1.follow(u2)  # john follows susan
        u1.follow(u4)  # john follows david
        u2.follow(u3)  # susan follows mary
        u3.follow(u4)  # mary follows david
        db.session.commit()

        # check the following posts of each user
        f1 = db.session.scalars(u1.following_posts()).all()
        f2 = db.session.scalars(u2.following_posts()).all()
        f3 = db.session.scalars(u3.following_posts()).all()
        f4 = db.session.scalars(u4.following_posts()).all()
        self.assertEqual(f1, [p2, p4, p1])
        self.assertEqual(f2, [p2, p3])
        self.assertEqual(f3, [p3, p4])
        self.assertEqual(f4, [p4])

    def test_user_repr(self):
        u = User(username='john', email='john@example.com')
        self.assertEqual(repr(u), '<User john>')

    def test_post_repr(self):
        u = User(username='john', email='john@example.com')
        p = Post(body='hello world', author=u)
        self.assertEqual(repr(p), '<Post hello world>')

    def test_message_repr(self):
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        m = Message(body='hi there', author=u1, recipient=u2)
        self.assertEqual(repr(m), '<Message hi there>')

    def test_notification_get_data(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        n = Notification(name='test', payload_json=json.dumps({'x': 42}),
                         user=u)
        db.session.add(n)
        db.session.commit()
        self.assertEqual(n.get_data(), {'x': 42})

    def test_posts_count(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        self.assertEqual(u.posts_count(), 0)

        p = Post(body='test post', author=u)
        db.session.add(p)
        db.session.commit()
        self.assertEqual(u.posts_count(), 1)

    def test_get_reset_password_token(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        token = u.get_reset_password_token()
        self.assertIsInstance(token, str)
        self.assertTrue(len(token) > 0)

    def test_verify_reset_password_token_valid(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        token = u.get_reset_password_token()
        verified = User.verify_reset_password_token(token)
        self.assertEqual(verified.id, u.id)

    def test_verify_reset_password_token_invalid(self):
        result = User.verify_reset_password_token('bad-token')
        self.assertIsNone(result)

    def test_unread_message_count(self):
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        db.session.add_all([u1, u2])
        db.session.commit()

        self.assertEqual(u2.unread_message_count(), 0)

        m = Message(body='hello', author=u1, recipient=u2)
        db.session.add(m)
        db.session.commit()
        self.assertEqual(u2.unread_message_count(), 1)

        u2.last_message_read_time = datetime.now(timezone.utc)
        db.session.commit()
        self.assertEqual(u2.unread_message_count(), 0)

    def test_add_notification(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()

        n = u.add_notification('msg_count', 5)
        db.session.commit()
        self.assertEqual(n.name, 'msg_count')
        self.assertEqual(n.get_data(), 5)
        self.assertEqual(n.user, u)

        # adding a notification with the same name replaces the old one
        n2 = u.add_notification('msg_count', 10)
        db.session.commit()
        self.assertEqual(n2.get_data(), 10)
        count = db.session.scalar(
            db.select(db.func.count()).select_from(
                u.notifications.select().where(
                    Notification.name == 'msg_count').subquery()))
        self.assertEqual(count, 1)

    def test_get_token_and_check_token(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()

        token = u.get_token()
        db.session.commit()
        self.assertIsInstance(token, str)
        self.assertEqual(len(token), 32)

        # calling get_token again returns the same token (not expired)
        same_token = u.get_token()
        self.assertEqual(token, same_token)

        # check_token returns the user
        found = User.check_token(token)
        self.assertEqual(found.id, u.id)

        # check_token with invalid token returns None
        self.assertIsNone(User.check_token('nonexistent'))

    def test_revoke_token(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()

        token = u.get_token()
        db.session.commit()
        self.assertIsNotNone(User.check_token(token))

        u.revoke_token()
        db.session.commit()
        self.assertIsNone(User.check_token(token))

    def test_load_user(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()

        loaded = load_user(str(u.id))
        self.assertEqual(loaded.id, u.id)

    def test_to_dict(self):
        u = User(username='john', email='john@example.com',
                 about_me='I like cats',
                 last_seen=datetime(2024, 1, 1, tzinfo=timezone.utc))
        db.session.add(u)
        db.session.commit()

        with self.app.test_request_context():
            data = u.to_dict()
            self.assertEqual(data['username'], 'john')
            self.assertEqual(data['about_me'], 'I like cats')
            self.assertEqual(data['post_count'], 0)
            self.assertEqual(data['follower_count'], 0)
            self.assertEqual(data['following_count'], 0)
            self.assertIn('self', data['_links'])
            self.assertIn('avatar', data['_links'])
            self.assertNotIn('email', data)

            data_with_email = u.to_dict(include_email=True)
            self.assertEqual(data_with_email['email'], 'john@example.com')

    def test_from_dict(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()

        u.from_dict({'username': 'john2', 'about_me': 'new bio'})
        self.assertEqual(u.username, 'john2')
        self.assertEqual(u.about_me, 'new bio')

    def test_from_dict_new_user(self):
        u = User(username='john', email='john@example.com')
        u.from_dict({'password': 'secret'}, new_user=True)
        self.assertIsNotNone(u.password_hash)
        self.assertTrue(u.check_password('secret'))

    def test_from_dict_existing_user_ignores_password(self):
        u = User(username='john', email='john@example.com')
        u.set_password('original')
        u.from_dict({'password': 'new_password'}, new_user=False)
        self.assertTrue(u.check_password('original'))

    def test_get_tasks_in_progress(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()

        t1 = Task(id='task-1', name='export_posts',
                  description='Exporting...', user=u, complete=False)
        t2 = Task(id='task-2', name='import_data',
                  description='Importing...', user=u, complete=True)
        db.session.add_all([t1, t2])
        db.session.commit()

        tasks = u.get_tasks_in_progress().all()
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0].id, 'task-1')

    def test_get_task_in_progress(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()

        t = Task(id='task-1', name='export_posts',
                 description='Exporting...', user=u, complete=False)
        db.session.add(t)
        db.session.commit()

        found = u.get_task_in_progress('export_posts')
        self.assertIsNotNone(found)
        self.assertEqual(found.id, 'task-1')

        not_found = u.get_task_in_progress('nonexistent')
        self.assertIsNone(not_found)

    @patch('app.models.rq.job.Job.fetch')
    def test_task_get_rq_job(self, mock_fetch):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()

        t = Task(id='task-1', name='export_posts',
                 description='Exporting...', user=u)
        db.session.add(t)
        db.session.commit()

        mock_job = MagicMock()
        mock_fetch.return_value = mock_job
        self.assertEqual(t.get_rq_job(), mock_job)

    @patch('app.models.rq.job.Job.fetch')
    def test_task_get_rq_job_not_found(self, mock_fetch):
        import rq as rq_mod
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()

        t = Task(id='task-1', name='export_posts',
                 description='Exporting...', user=u)
        db.session.add(t)
        db.session.commit()

        mock_fetch.side_effect = rq_mod.exceptions.NoSuchJobError
        self.assertIsNone(t.get_rq_job())

    @patch('app.models.rq.job.Job.fetch')
    def test_task_get_progress(self, mock_fetch):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()

        t = Task(id='task-1', name='export_posts',
                 description='Exporting...', user=u)
        db.session.add(t)
        db.session.commit()

        mock_job = MagicMock()
        mock_job.meta = {'progress': 75}
        mock_fetch.return_value = mock_job
        self.assertEqual(t.get_progress(), 75)

    @patch('app.models.rq.job.Job.fetch')
    def test_task_get_progress_no_job(self, mock_fetch):
        import rq as rq_mod
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()

        t = Task(id='task-1', name='export_posts',
                 description='Exporting...', user=u)
        db.session.add(t)
        db.session.commit()

        mock_fetch.side_effect = rq_mod.exceptions.NoSuchJobError
        self.assertEqual(t.get_progress(), 100)

    def test_launch_task(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()

        mock_job = MagicMock()
        mock_job.get_id.return_value = 'rq-job-123'
        self.app.task_queue = MagicMock()
        self.app.task_queue.enqueue.return_value = mock_job

        task = u.launch_task('export_posts', 'Exporting posts...')
        db.session.commit()

        self.assertEqual(task.id, 'rq-job-123')
        self.assertEqual(task.name, 'export_posts')
        self.assertEqual(task.description, 'Exporting posts...')
        self.assertEqual(task.user, u)
        self.app.task_queue.enqueue.assert_called_once()


class SearchableMixinCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestConfig)
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.app_context.pop()

    @patch('app.models.query_index')
    def test_search_with_results(self, mock_query_index):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()

        p1 = Post(body='flask is great', author=u)
        p2 = Post(body='python rocks', author=u)
        db.session.add_all([p1, p2])
        db.session.commit()

        mock_query_index.return_value = ([p1.id, p2.id], 2)
        results, total = Post.search('flask', 1, 20)
        results = list(results)
        self.assertEqual(total, 2)
        self.assertEqual(len(results), 2)

    @patch('app.models.query_index')
    def test_search_no_results(self, mock_query_index):
        mock_query_index.return_value = ([], 0)
        results, total = Post.search('nothing', 1, 20)
        self.assertEqual(results, [])
        self.assertEqual(total, 0)

    @patch('app.models.add_to_index')
    def test_reindex(self, mock_add_to_index):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()

        p = Post(body='test post', author=u)
        db.session.add(p)
        db.session.commit()

        Post.reindex()
        mock_add_to_index.assert_called()

    @patch('app.models.remove_from_index')
    @patch('app.models.add_to_index')
    def test_after_commit_update_and_delete(self, mock_add, mock_remove):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()

        p = Post(body='original', author=u)
        db.session.add(p)
        db.session.commit()

        mock_add.reset_mock()
        mock_remove.reset_mock()

        # update triggers add_to_index
        p.body = 'updated'
        db.session.commit()
        mock_add.assert_called()

        mock_add.reset_mock()
        mock_remove.reset_mock()

        # delete triggers remove_from_index
        db.session.delete(p)
        db.session.commit()
        mock_remove.assert_called()


class PaginatedAPIMixinCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestConfig)
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.app_context.pop()

    def test_to_collection_dict(self):
        u = User(username='john', email='john@example.com',
                 last_seen=datetime(2024, 1, 1, tzinfo=timezone.utc))
        db.session.add(u)
        db.session.commit()

        import sqlalchemy as sa
        query = sa.select(User)

        with self.app.test_request_context():
            data = User.to_collection_dict(query, page=1, per_page=10,
                                           endpoint='api.get_users')
            self.assertIn('items', data)
            self.assertIn('_meta', data)
            self.assertIn('_links', data)
            self.assertEqual(data['_meta']['page'], 1)
            self.assertEqual(data['_meta']['per_page'], 10)
            self.assertEqual(data['_meta']['total_items'], 1)
            self.assertIsNotNone(data['_links']['self'])
            self.assertIsNone(data['_links']['next'])
            self.assertIsNone(data['_links']['prev'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
