from django.urls import path

from .views import MemoryPinDetailView, MemoryPinReportView, MemoryPinsView, MemoryStartView

urlpatterns = [
    path('start/', MemoryStartView.as_view(), name='memory-start'),
    path('pins/', MemoryPinsView.as_view(), name='memory-pins'),
    path('pins/<uuid:pk>/', MemoryPinDetailView.as_view(), name='memory-pin'),
    path('pins/<uuid:pk>/report/', MemoryPinReportView.as_view(), name='memory-pin-report'),
]
