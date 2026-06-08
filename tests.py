#!/usr/bin/env python
from datetime import datetime, timezone, timedelta
import json
import unittest
from unittest.mock import patch, MagicMock
from app import create_app, db
from app.models import (User, Post, Message, Notification, Task, load_user)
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
        db.session.add(u)
        db.session.commit()
        p = Post(body='hello world', author=u)
        self.assertEqual(repr(p), '<Post hello world>')

    def test_message_repr(self):
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        db.session.add_all([u1, u2])
        db.session.commit()
        m = Message(body='test message', author=u1, recipient=u2)
        self.assertEqual(repr(m), '<Message test message>')

    def test_reset_password_token(self):
        u = User(username='john', email='john@example.com')
        u.set_password('cat')
        db.session.add(u)
        db.session.commit()
        token = u.get_reset_password_token()
        self.assertIsNotNone(token)
        verified_user = User.verify_reset_password_token(token)
        self.assertEqual(verified_user.id, u.id)

    def test_reset_password_token_invalid(self):
        result = User.verify_reset_password_token('bad-token')
        self.assertIsNone(result)

    def test_reset_password_token_expired(self):
        u = User(username='john', email='john@example.com')
        u.set_password('cat')
        db.session.add(u)
        db.session.commit()
        token = u.get_reset_password_token(expires_in=-1)
        result = User.verify_reset_password_token(token)
        self.assertIsNone(result)

    def test_posts_count(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        self.assertEqual(u.posts_count(), 0)
        p = Post(body='test post', author=u)
        db.session.add(p)
        db.session.commit()
        self.assertEqual(u.posts_count(), 1)

    def test_unread_message_count(self):
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        db.session.add_all([u1, u2])
        db.session.commit()
        self.assertEqual(u2.unread_message_count(), 0)
        m = Message(body='hello', author=u1, recipient=u2,
                    timestamp=datetime.now(timezone.utc))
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
        n = u.add_notification('test_notif', {'value': 42})
        db.session.commit()
        self.assertEqual(n.name, 'test_notif')
        self.assertEqual(n.get_data(), {'value': 42})
        # adding a notification with the same name replaces the old one
        n2 = u.add_notification('test_notif', {'value': 99})
        db.session.commit()
        notifications = db.session.scalars(u.notifications.select()).all()
        self.assertEqual(len(notifications), 1)
        self.assertEqual(n2.get_data(), {'value': 99})

    def test_to_dict(self):
        u = User(username='john', email='john@example.com',
                 about_me='Hello!',
                 last_seen=datetime(2024, 1, 1, tzinfo=timezone.utc))
        db.session.add(u)
        db.session.commit()
        data = u.to_dict()
        self.assertEqual(data['username'], 'john')
        self.assertEqual(data['about_me'], 'Hello!')
        self.assertEqual(data['post_count'], 0)
        self.assertEqual(data['follower_count'], 0)
        self.assertEqual(data['following_count'], 0)
        self.assertIn('self', data['_links'])
        self.assertIn('avatar', data['_links'])
        self.assertNotIn('email', data)

    def test_to_dict_include_email(self):
        u = User(username='john', email='john@example.com',
                 last_seen=datetime(2024, 1, 1, tzinfo=timezone.utc))
        db.session.add(u)
        db.session.commit()
        data = u.to_dict(include_email=True)
        self.assertEqual(data['email'], 'john@example.com')

    def test_from_dict_new_user(self):
        u = User()
        u.from_dict({
            'username': 'newuser',
            'email': 'new@example.com',
            'about_me': 'I am new',
            'password': 'secret'
        }, new_user=True)
        self.assertEqual(u.username, 'newuser')
        self.assertEqual(u.email, 'new@example.com')
        self.assertEqual(u.about_me, 'I am new')
        self.assertTrue(u.check_password('secret'))

    def test_from_dict_existing_user(self):
        u = User(username='old', email='old@example.com')
        u.set_password('oldpass')
        u.from_dict({
            'username': 'updated',
            'password': 'newpass'
        }, new_user=False)
        self.assertEqual(u.username, 'updated')
        # password should NOT be changed for existing user
        self.assertTrue(u.check_password('oldpass'))

    def test_get_token_and_check_token(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        token = u.get_token()
        self.assertIsNotNone(token)
        self.assertEqual(len(token), 32)
        db.session.commit()
        # check_token with valid token
        found = User.check_token(token)
        self.assertEqual(found.id, u.id)
        # same token returned when not near expiry
        token2 = u.get_token()
        self.assertEqual(token, token2)

    def test_revoke_token(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        token = u.get_token()
        db.session.commit()
        u.revoke_token()
        db.session.commit()
        self.assertIsNone(User.check_token(token))

    def test_check_token_invalid(self):
        self.assertIsNone(User.check_token('nonexistent-token'))

    def test_load_user(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        loaded = load_user(str(u.id))
        self.assertEqual(loaded.id, u.id)

    def test_launch_task(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        mock_job = MagicMock()
        mock_job.get_id.return_value = 'test-job-id'
        with patch.object(self.app.task_queue, 'enqueue',
                          return_value=mock_job):
            task = u.launch_task('export_posts', 'Exporting...')
            db.session.commit()
        self.assertEqual(task.id, 'test-job-id')
        self.assertEqual(task.name, 'export_posts')
        self.assertEqual(task.description, 'Exporting...')
        self.assertFalse(task.complete)

    def test_get_tasks_in_progress(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        t1 = Task(id='task-1', name='export_posts',
                  description='Exporting...', user=u, complete=False)
        t2 = Task(id='task-2', name='import_posts',
                  description='Importing...', user=u, complete=True)
        db.session.add_all([t1, t2])
        db.session.commit()
        in_progress = list(u.get_tasks_in_progress())
        self.assertEqual(len(in_progress), 1)
        self.assertEqual(in_progress[0].id, 'task-1')

    def test_get_task_in_progress(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        t1 = Task(id='task-1', name='export_posts',
                  description='Exporting...', user=u, complete=False)
        t2 = Task(id='task-2', name='export_posts',
                  description='Done', user=u, complete=True)
        db.session.add_all([t1, t2])
        db.session.commit()
        found = u.get_task_in_progress('export_posts')
        self.assertIsNotNone(found)
        self.assertEqual(found.id, 'task-1')
        self.assertIsNone(u.get_task_in_progress('nonexistent'))

    def test_task_get_rq_job_and_progress(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        t = Task(id='task-1', name='export_posts',
                 description='Exporting...', user=u, complete=False)
        db.session.add(t)
        db.session.commit()
        # when rq job not found, get_rq_job returns None
        import rq as rq_module
        with patch('rq.job.Job.fetch',
                   side_effect=rq_module.exceptions.NoSuchJobError):
            self.assertIsNone(t.get_rq_job())
        # progress returns 100 when job is None (task finished)
        with patch('rq.job.Job.fetch',
                   side_effect=rq_module.exceptions.NoSuchJobError):
            self.assertEqual(t.get_progress(), 100)
        # when rq job exists with progress meta
        mock_job = MagicMock()
        mock_job.meta = {'progress': 50}
        with patch('rq.job.Job.fetch', return_value=mock_job):
            self.assertEqual(t.get_rq_job(), mock_job)
            self.assertEqual(t.get_progress(), 50)

    def test_notification_get_data(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        n = Notification(name='test', user=u,
                         payload_json=json.dumps([1, 2, 3]))
        db.session.add(n)
        db.session.commit()
        self.assertEqual(n.get_data(), [1, 2, 3])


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
    def test_search_empty_results(self, mock_query_index):
        mock_query_index.return_value = ([], 0)
        results, total = Post.search('nothing', 1, 20)
        self.assertEqual(results, [])
        self.assertEqual(total, 0)

    @patch('app.models.query_index')
    def test_search_with_results(self, mock_query_index):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        p = Post(body='searchable post', author=u)
        db.session.add(p)
        db.session.commit()
        mock_query_index.return_value = ([p.id], 1)
        results, total = Post.search('searchable', 1, 20)
        self.assertEqual(total, 1)
        result_list = list(results)
        self.assertEqual(len(result_list), 1)
        self.assertEqual(result_list[0].body, 'searchable post')

    @patch('app.models.add_to_index')
    def test_before_and_after_commit_add(self, mock_add_to_index):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        p = Post(body='new post', author=u)
        db.session.add(p)
        db.session.commit()
        mock_add_to_index.assert_called()

    @patch('app.models.add_to_index')
    def test_after_commit_update(self, mock_add_to_index):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        p = Post(body='original', author=u)
        db.session.add(p)
        db.session.commit()
        mock_add_to_index.reset_mock()
        p.body = 'updated'
        db.session.commit()
        mock_add_to_index.assert_called()

    @patch('app.models.remove_from_index')
    def test_after_commit_delete(self, mock_remove_from_index):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        p = Post(body='to be deleted', author=u)
        db.session.add(p)
        db.session.commit()
        db.session.delete(p)
        db.session.commit()
        mock_remove_from_index.assert_called()

    @patch('app.models.add_to_index')
    def test_reindex(self, mock_add_to_index):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        p1 = Post(body='post one', author=u)
        p2 = Post(body='post two', author=u)
        db.session.add_all([p1, p2])
        db.session.commit()
        mock_add_to_index.reset_mock()
        Post.reindex()
        self.assertEqual(mock_add_to_index.call_count, 2)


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
        u.set_password('cat')
        db.session.add(u)
        db.session.commit()
        import sqlalchemy as sa
        query = sa.select(User)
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

    def test_to_collection_dict_with_pagination(self):
        for i in range(3):
            u = User(username=f'user{i}', email=f'user{i}@example.com',
                     last_seen=datetime(2024, 1, 1, tzinfo=timezone.utc))
            u.set_password('cat')
            db.session.add(u)
        db.session.commit()
        import sqlalchemy as sa
        query = sa.select(User)
        data = User.to_collection_dict(query, page=1, per_page=2,
                                       endpoint='api.get_users')
        self.assertEqual(len(data['items']), 2)
        self.assertEqual(data['_meta']['total_items'], 3)
        self.assertEqual(data['_meta']['total_pages'], 2)
        self.assertIsNotNone(data['_links']['next'])
        self.assertIsNone(data['_links']['prev'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
