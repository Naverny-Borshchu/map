"""
Приватність облікових записів: /api/users/ та /api/profile/ (NAV-168).

Заміряно на проді 01.10.2026: обидва списки відповідали анонімному запиту 200
і віддавали пошту кожного користувача, а /api/profile/ ще й google_id. За логами
nginx їх із 17.09 уже вигрібали сторонні краулери. Фронтенд жоден з двох списків
не викликає, тож закриваємо їх без втрати функціональності.
"""

from django.contrib.auth.models import User
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from core.models import UserProfile


class TestUsersEndpointIsStaffOnly(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="taster", email="taster@example.com", password="x")
        cls.staff = User.objects.create_user(username="ops", email="ops@example.com", password="x", is_staff=True)

    def test_guest_cannot_list_or_read_users(self):
        listed = self.client.get(reverse("user-list"))
        detail = self.client.get(reverse("user-detail", kwargs={"pk": self.user.pk}))

        self.assertEqual(listed.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(detail.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertNotIn("taster@example.com", listed.content.decode())
        self.assertNotIn("taster@example.com", detail.content.decode())

    def test_signed_in_user_cannot_list_or_read_users(self):
        self.client.force_authenticate(user=self.user)

        listed = self.client.get(reverse("user-list"))
        detail = self.client.get(reverse("user-detail", kwargs={"pk": self.staff.pk}))

        self.assertEqual(listed.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(detail.status_code, status.HTTP_403_FORBIDDEN)

    def test_staff_can_list_users(self):
        self.client.force_authenticate(user=self.staff)

        response = self.client.get(reverse("user-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 2)


class TestProfileEndpointIsOwnerOnly(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="account-a", email="a@example.com", password="x")
        cls.other = User.objects.create_user(username="account-b", email="b@example.com", password="x")
        cls.staff = User.objects.create_user(username="ops", email="ops@example.com", password="x", is_staff=True)
        cls.profile = UserProfile.objects.create(user=cls.user, google_id="sub-a", given_name="A")
        cls.other_profile = UserProfile.objects.create(user=cls.other, google_id="sub-b", given_name="B")

    def test_guest_cannot_list_or_read_profiles(self):
        listed = self.client.get(reverse("profile-list"))
        detail = self.client.get(reverse("profile-detail", kwargs={"pk": self.other_profile.pk}))
        me = self.client.get(reverse("profile-me"))

        for response in (listed, detail, me):
            self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
            body = response.content.decode()
            self.assertNotIn("b@example.com", body)
            self.assertNotIn("sub-b", body)

    def test_list_returns_only_own_profile(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.get(reverse("profile-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["email"], "a@example.com")
        self.assertNotIn("b@example.com", response.content.decode())

    def test_cannot_read_another_users_profile(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.get(reverse("profile-detail", kwargs={"pk": self.other_profile.pk}))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_cannot_change_another_users_email(self):
        """
        Раніше будь-який залогінений користувач міг PATCH-нути чужий профіль,
        зокрема пошту, по якій вхід через Google шукає обліковий запис.
        """
        self.client.force_authenticate(user=self.user)

        response = self.client.patch(
            reverse("profile-detail", kwargs={"pk": self.other_profile.pk}),
            {"email": "attacker@example.com"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.other.refresh_from_db()
        self.assertEqual(self.other.email, "b@example.com")

    def test_cannot_delete_another_users_profile(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.delete(reverse("profile-detail", kwargs={"pk": self.other_profile.pk}))

        self.assertIn(response.status_code, (status.HTTP_404_NOT_FOUND, status.HTTP_405_METHOD_NOT_ALLOWED))
        self.assertTrue(UserProfile.objects.filter(pk=self.other_profile.pk).exists())

    def test_me_reads_and_updates_own_profile(self):
        self.client.force_authenticate(user=self.user)

        read = self.client.get(reverse("profile-me"))
        updated = self.client.patch(reverse("profile-me"), {"country": "UA"}, format="json")

        self.assertEqual(read.status_code, status.HTTP_200_OK)
        self.assertEqual(read.data["email"], "a@example.com")
        self.assertEqual(updated.status_code, status.HTTP_200_OK)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.country, "UA")

    def test_staff_sees_all_profiles(self):
        self.client.force_authenticate(user=self.staff)

        response = self.client.get(reverse("profile-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 2)


class TestProfileEmailIsNotUserWritable(APITestCase):
    """
    Вхід через Google шукає обліковий запис за поштою (oauth_google.py), тож
    якщо пошту можна вписати собі будь-яку, нею можна зайняти чужу адресу ще
    до першого входу власника. Пошта приходить тільки від Google.
    """

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="account-a", email="a@example.com", password="x")
        cls.profile = UserProfile.objects.create(user=cls.user, given_name="A")

    def test_own_email_cannot_be_overwritten_via_api(self):
        self.client.force_authenticate(user=self.user)

        via_me = self.client.patch(reverse("profile-me"), {"email": "victim@example.com"}, format="json")
        via_pk = self.client.patch(
            reverse("profile-detail", kwargs={"pk": self.profile.pk}),
            {"email": "victim@example.com", "country": "UA"},
            format="json",
        )

        self.assertEqual(via_me.status_code, status.HTTP_200_OK)
        self.assertEqual(via_pk.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(self.user.email, "a@example.com")
        self.assertEqual(self.profile.country, "UA")
