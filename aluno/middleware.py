from types import SimpleNamespace
from django.shortcuts import redirect

class SimpleUserMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user_id = request.session.get('user_id')
        username = request.session.get('username')

        if user_id and username:
            request.user = SimpleNamespace(id=user_id, username=username, is_authenticated=True)
        else:
            request.user = SimpleNamespace(is_authenticated=False)
            if request.path != '/' and not request.path.startswith(('/register/', '/webhook/', '/static/', '/favicon.ico')):
                return redirect('login')

        response = self.get_response(request)
        return response