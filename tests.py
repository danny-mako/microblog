#!/usr/bin/env python
from datetime import datetime, timezone, timedelta
from time import time
import unittest
import jwt
from app import create_app, db
from app.models import User, Post, Message, Task, load_user
from config import Config


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = 'sqlite://'
    ELASTICSEARCH_URL = None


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

    def test_repr(self):
        u = User(username='john', email='john@example.com')
        p = Post(body='hello world', author=u)
        m = Message(body='hi', author=u, recipient=u)
        self.assertEqual(repr(u), '<User john>')
        self.assertEqual(repr(p), '<Post hello world>')
        self.assertEqual(repr(m), '<Message hi>')

    def test_load_user(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        self.assertEqual(load_user(u.id), u)
        self.assertEqual(load_user(str(u.id)), u)
        self.assertIsNone(load_user(999))

    def test_reset_password_token(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        token = u.get_reset_password_token()
        self.assertEqual(User.verify_reset_password_token(token), u)

    def test_reset_password_token_invalid(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        self.assertIsNone(User.verify_reset_password_token('not-a-token'))

    def test_reset_password_token_expired(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        token = u.get_reset_password_token(expires_in=-1)
        self.assertIsNone(User.verify_reset_password_token(token))

    def test_reset_password_token_missing_user(self):
        # a validly signed token whose user id does not exist returns None
        token = jwt.encode(
            {'reset_password': 999, 'exp': time() + 600},
            self.app.config['SECRET_KEY'], algorithm='HS256')
        self.assertIsNone(User.verify_reset_password_token(token))

    def test_get_token_creates_and_caches(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        token = u.get_token()
        self.assertIsNotNone(token)
        # a second call while the token is still valid returns the same token
        self.assertEqual(u.get_token(), token)

    def test_get_token_renews_when_expiring(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        # a token that expires within the 60s grace window is replaced
        old_token = u.get_token(expires_in=30)
        new_token = u.get_token()
        self.assertNotEqual(new_token, old_token)

    def test_check_token(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        token = u.get_token()
        db.session.commit()
        self.assertEqual(User.check_token(token), u)
        self.assertIsNone(User.check_token('bad-token'))

    def test_revoke_token(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        token = u.get_token()
        db.session.commit()
        self.assertEqual(User.check_token(token), u)
        u.revoke_token()
        db.session.commit()
        self.assertIsNone(User.check_token(token))

    def test_counts(self):
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        db.session.add_all([u1, u2])
        db.session.commit()
        self.assertEqual(u1.posts_count(), 0)
        self.assertEqual(u1.followers_count(), 0)
        self.assertEqual(u1.following_count(), 0)

        db.session.add_all([
            Post(body='first', author=u1),
            Post(body='second', author=u1),
        ])
        u1.follow(u2)
        u2.follow(u1)
        db.session.commit()

        self.assertEqual(u1.posts_count(), 2)
        self.assertEqual(u1.following_count(), 1)
        self.assertEqual(u1.followers_count(), 1)

    def test_unread_message_count(self):
        u1 = User(username='john', email='john@example.com')
        u2 = User(username='susan', email='susan@example.com')
        db.session.add_all([u1, u2])
        db.session.commit()
        self.assertEqual(u2.unread_message_count(), 0)

        now = datetime.now(timezone.utc)
        db.session.add_all([
            Message(author=u1, recipient=u2, body='one',
                    timestamp=now - timedelta(seconds=10)),
            Message(author=u1, recipient=u2, body='two',
                    timestamp=now),
        ])
        db.session.commit()
        self.assertEqual(u2.unread_message_count(), 2)

        # marking messages as read excludes earlier messages
        u2.last_message_read_time = now - timedelta(seconds=5)
        db.session.commit()
        self.assertEqual(u2.unread_message_count(), 1)

    def test_notifications(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        n = u.add_notification('unread_message_count', 3)
        db.session.commit()
        self.assertEqual(n.get_data(), 3)
        self.assertEqual(
            db.session.scalar(u.notifications.select()).get_data(), 3)

        # adding a notification with the same name replaces the old one
        u.add_notification('unread_message_count', 5)
        db.session.commit()
        notifications = db.session.scalars(u.notifications.select()).all()
        self.assertEqual(len(notifications), 1)
        self.assertEqual(notifications[0].get_data(), 5)

    def test_tasks_in_progress(self):
        u = User(username='john', email='john@example.com')
        db.session.add(u)
        db.session.commit()
        self.assertIsNone(u.get_task_in_progress('export_posts'))
        self.assertEqual(list(u.get_tasks_in_progress()), [])

        t1 = Task(id='abc', name='export_posts',
                  description='Exporting posts...', user=u)
        t2 = Task(id='def', name='other_task', user=u, complete=True)
        db.session.add_all([t1, t2])
        db.session.commit()

        self.assertEqual(u.get_task_in_progress('export_posts'), t1)
        self.assertIsNone(u.get_task_in_progress('other_task'))
        self.assertEqual(list(u.get_tasks_in_progress()), [t1])

    def test_to_dict(self):
        u = User(username='john', email='john@example.com',
                 about_me='hello')
        db.session.add(u)
        db.session.commit()
        # to_dict builds URLs via url_for, which needs a request context
        with self.app.test_request_context():
            data = u.to_dict()
            data_with_email = u.to_dict(include_email=True)
        self.assertEqual(data['username'], 'john')
        self.assertEqual(data['about_me'], 'hello')
        self.assertEqual(data['post_count'], 0)
        self.assertEqual(data['follower_count'], 0)
        self.assertEqual(data['following_count'], 0)
        self.assertIn('avatar', data['_links'])
        self.assertNotIn('email', data)
        self.assertEqual(data_with_email['email'], 'john@example.com')

    def test_from_dict(self):
        u = User(username='john', email='john@example.com')
        u.from_dict(
            {'username': 'john2', 'email': 'john2@example.com',
             'about_me': 'updated', 'password': 'secret'},
            new_user=False)
        self.assertEqual(u.username, 'john2')
        self.assertEqual(u.email, 'john2@example.com')
        self.assertEqual(u.about_me, 'updated')
        # password is ignored when new_user is False
        self.assertIsNone(u.password_hash)

    def test_from_dict_new_user(self):
        u = User()
        u.from_dict(
            {'username': 'john', 'email': 'john@example.com',
             'password': 'secret'},
            new_user=True)
        self.assertEqual(u.username, 'john')
        self.assertEqual(u.email, 'john@example.com')
        self.assertTrue(u.check_password('secret'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
