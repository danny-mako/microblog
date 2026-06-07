#!/usr/bin/env python
from datetime import datetime, timezone, timedelta
import json
import unittest
from unittest.mock import patch, MagicMock
import redis
import rq
from app import create_app, db
from app.models import User, Post, Message, Notification, Task, load_user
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

    def test_posts_count(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        self.assertEqual(u.posts_count(), 0)
        p = Post(body='test post', author=u)
        db.session.add(p)
        db.session.commit()
        self.assertEqual(u.posts_count(), 1)

    def test_reset_password_token(self):
        u = User(username='susan', email='susan@example.com')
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
        u = User(username='susan', email='susan@example.com')
        u.set_password('cat')
        db.session.add(u)
        db.session.commit()
        token = u.get_reset_password_token(expires_in=0)
        result = User.verify_reset_password_token(token)
        self.assertIsNone(result)

    def test_to_dict(self):
        u = User(username='john', email='john@example.com',
                 about_me='Hello!',
                 last_seen=datetime(2024, 1, 1, tzinfo=timezone.utc))
        db.session.add(u)
        db.session.commit()
        data = u.to_dict()
        self.assertEqual(data['username'], 'john')
        self.assertEqual(data['about_me'], 'Hello!')
        self.assertIn('post_count', data)
        self.assertIn('follower_count', data)
        self.assertIn('following_count', data)
        self.assertIn('_links', data)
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
            'username': 'alice',
            'email': 'alice@example.com',
            'about_me': 'Hi there',
            'password': 'secret'
        }, new_user=True)
        self.assertEqual(u.username, 'alice')
        self.assertEqual(u.email, 'alice@example.com')
        self.assertEqual(u.about_me, 'Hi there')
        self.assertTrue(u.check_password('secret'))

    def test_from_dict_existing_user(self):
        u = User(username='bob', email='bob@example.com')
        u.set_password('old')
        u.from_dict({'username': 'bobby', 'password': 'new'}, new_user=False)
        self.assertEqual(u.username, 'bobby')
        # password should not change for existing user
        self.assertTrue(u.check_password('old'))

    def test_get_token(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        token = u.get_token()
        self.assertIsNotNone(token)
        self.assertEqual(len(token), 32)
        # calling again returns the same cached token
        same_token = u.get_token()
        self.assertEqual(token, same_token)

    def test_revoke_token(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        token = u.get_token()
        u.revoke_token()
        db.session.commit()
        result = User.check_token(token)
        self.assertIsNone(result)

    def test_check_token(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        token = u.get_token()
        db.session.commit()
        found = User.check_token(token)
        self.assertEqual(found.id, u.id)
        # non-existent token
        self.assertIsNone(User.check_token('no-such-token'))

    def test_unread_message_count(self):
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        db.session.add_all([u1, u2])
        db.session.commit()
        self.assertEqual(u1.unread_message_count(), 0)
        msg = Message(author=u2, recipient=u1, body='hello')
        db.session.add(msg)
        db.session.commit()
        self.assertEqual(u1.unread_message_count(), 1)
        # mark as read
        u1.last_message_read_time = datetime.now(timezone.utc)
        db.session.commit()
        self.assertEqual(u1.unread_message_count(), 0)

    def test_add_notification(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        n = u.add_notification('test_notif', {'value': 42})
        db.session.commit()
        self.assertEqual(n.name, 'test_notif')
        self.assertEqual(n.get_data(), {'value': 42})
        # adding another notification with the same name replaces the old one
        u.add_notification('test_notif', {'value': 99})
        db.session.commit()
        notifs = db.session.scalars(u.notifications.select()).all()
        self.assertEqual(len(notifs), 1)
        self.assertEqual(notifs[0].get_data(), {'value': 99})

    def test_load_user(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        loaded = load_user(str(u.id))
        self.assertEqual(loaded.id, u.id)


class PostModelCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestConfig)
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.app_context.pop()

    def test_post_repr(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        p = Post(body='hello world', author=u)
        self.assertEqual(repr(p), '<Post hello world>')


class MessageModelCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestConfig)
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.app_context.pop()

    def test_message_repr(self):
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        db.session.add_all([u1, u2])
        db.session.commit()
        m = Message(author=u1, recipient=u2, body='hi there')
        self.assertEqual(repr(m), '<Message hi there>')


class NotificationModelCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestConfig)
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.app_context.pop()

    def test_notification_get_data(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        n = Notification(name='test', user=u,
                         payload_json=json.dumps({'key': 'value'}))
        db.session.add(n)
        db.session.commit()
        self.assertEqual(n.get_data(), {'key': 'value'})


class TaskModelCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestConfig)
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.app_context.pop()

    def test_get_rq_job_no_redis(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        t = Task(id='test-task-id', name='export_posts',
                 description='Exporting...', user=u)
        db.session.add(t)
        db.session.commit()
        with patch('rq.job.Job.fetch',
                   side_effect=redis.exceptions.RedisError):
            self.assertIsNone(t.get_rq_job())

    def test_get_progress_no_job(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        t = Task(id='test-task-id', name='export_posts',
                 description='Exporting...', user=u)
        db.session.add(t)
        db.session.commit()
        with patch('rq.job.Job.fetch',
                   side_effect=rq.exceptions.NoSuchJobError):
            self.assertEqual(t.get_progress(), 100)

    def test_get_progress_with_job(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        t = Task(id='test-task-id', name='export_posts',
                 description='Exporting...', user=u)
        db.session.add(t)
        db.session.commit()
        mock_job = MagicMock()
        mock_job.meta = {'progress': 50}
        with patch('rq.job.Job.fetch', return_value=mock_job):
            self.assertEqual(t.get_progress(), 50)

    def test_get_tasks_in_progress(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        t1 = Task(id='task-1', name='export', description='d', user=u,
                  complete=False)
        t2 = Task(id='task-2', name='import', description='d', user=u,
                  complete=True)
        db.session.add_all([t1, t2])
        db.session.commit()
        in_progress = list(u.get_tasks_in_progress())
        self.assertEqual(len(in_progress), 1)
        self.assertEqual(in_progress[0].id, 'task-1')

    def test_get_task_in_progress(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        t = Task(id='task-1', name='export', description='d', user=u,
                 complete=False)
        db.session.add(t)
        db.session.commit()
        found = u.get_task_in_progress('export')
        self.assertIsNotNone(found)
        self.assertEqual(found.id, 'task-1')
        not_found = u.get_task_in_progress('nonexistent')
        self.assertIsNone(not_found)


if __name__ == '__main__':
    unittest.main(verbosity=2)
