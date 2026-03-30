// API Base URL
const API_BASE = '';

// Check if already logged in
function checkAuth() {
    const token = localStorage.getItem('token');
    const user = JSON.parse(localStorage.getItem('user') || '{}');

    if (token && user.role) {
        // Redirect to appropriate dashboard
        const currentPage = window.location.pathname;
        if (currentPage === '/login' || currentPage === '/register' || currentPage === '/') {
            redirectToDashboard(user.role);
        }
    }
}

// Redirect to dashboard based on role
function redirectToDashboard(role) {
    const dashboards = {
        'CME': '/cme.html',
        'Production': '/production.html',
        'Auditor': '/auditor.html',
        'User': '/user.html'
    };
    window.location.href = dashboards[role] || '/login';
}

// Show error message
function showError(message) {
    const errorDiv = document.getElementById('errorMessage');
    if (errorDiv) {
        errorDiv.textContent = message;
        errorDiv.classList.add('show');
        setTimeout(() => {
            errorDiv.classList.remove('show');
        }, 5000);
    }
}

// Show success message
function showSuccess(message) {
    const successDiv = document.getElementById('successMessage');
    if (successDiv) {
        successDiv.textContent = message;
        successDiv.classList.add('show');
        setTimeout(() => {
            successDiv.classList.remove('show');
        }, 3000);
    }
}

// Set button loading state
function setButtonLoading(button, loading) {
    if (loading) {
        button.classList.add('loading');
        button.disabled = true;
    } else {
        button.classList.remove('loading');
        button.disabled = false;
    }
}

// Login Form Handler
if (document.getElementById('loginForm')) {
    checkAuth(); // Check if already logged in

    document.getElementById('loginForm').addEventListener('submit', async (e) => {
        e.preventDefault();

        const username = document.getElementById('username').value.trim();
        const password = document.getElementById('password').value;
        const loginBtn = document.getElementById('loginBtn');

        setButtonLoading(loginBtn, true);

        try {
            const response = await fetch(`${API_BASE}/login`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({ username, password })
            });

            const data = await response.json();

            if (response.ok) {
                // Save token and user info
                localStorage.setItem('token', data.token);
                localStorage.setItem('user', JSON.stringify(data.user));

                // Redirect to appropriate dashboard
                redirectToDashboard(data.user.role);
            } else {
                showError(data.detail || 'Login failed. Please check your credentials.');
            }
        } catch (error) {
            console.error('Login error:', error);
            showError('Connection error. Please check if the server is running.');
        } finally {
            setButtonLoading(loginBtn, false);
        }
    });
}

// Register Form Handler
if (document.getElementById('registerForm')) {
    checkAuth(); // Check if already logged in

    document.getElementById('registerForm').addEventListener('submit', async (e) => {
        e.preventDefault();

        const fullName = document.getElementById('fullName').value.trim();
        const username = document.getElementById('username').value.trim();
        const password = document.getElementById('password').value;
        const role = document.getElementById('role').value;
        const registerBtn = document.getElementById('registerBtn');

        if (!role) {
            showError('Please select a role');
            return;
        }

        if (password.length < 6) {
            showError('Password must be at least 6 characters');
            return;
        }

        setButtonLoading(registerBtn, true);

        try {
            const response = await fetch(`${API_BASE}/register`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({
                    username,
                    password,
                    role,
                    full_name: fullName
                })
            });

            const data = await response.json();

            if (response.ok) {
                showSuccess('Account created successfully! Redirecting to login...');
                setTimeout(() => {
                    window.location.href = '/login';
                }, 2000);
            } else {
                showError(data.detail || 'Registration failed. Please try again.');
            }
        } catch (error) {
            console.error('Registration error:', error);
            showError('Connection error. Please check if the server is running.');
        } finally {
            setButtonLoading(registerBtn, false);
        }
    });
}

// Logout function (used in dashboard pages)
async function logout() {
    try {
        await apiFetch('/logout', { method: 'POST' });
    } catch (e) {
        console.warn('Backend logout failed or ignored:', e);
    }
    localStorage.removeItem('token');
    localStorage.removeItem('user');
    sessionStorage.clear();
    window.location.href = '/login';
}

// Get authorization header
function getAuthHeader() {
    const token = localStorage.getItem('token');
    return token ? `Bearer ${token}` : '';
}

// Shared API fetch utility — prepends API_BASE and injects auth header
async function apiFetch(path, opts) {
    opts = opts || {};
    opts.headers = Object.assign({
        'Authorization': getAuthHeader(),
        'Content-Type': 'application/json'
    }, opts.headers || {});
    const resp = await fetch(API_BASE + path, opts);
    return resp;
}

// Check if user is authenticated
function requireAuth(allowedRole = null) {
    const token = localStorage.getItem('token');
    const user = JSON.parse(localStorage.getItem('user') || '{}');

    if (!token || !user.role) {
        window.location.href = '/login';
        return false;
    }

    if (allowedRole && user.role !== allowedRole) {
        // if allowed role is an array of roles:
        if (Array.isArray(allowedRole) && !allowedRole.includes(user.role)) {
            alert(`Access denied. You do not have the required role.`);
            redirectToDashboard(user.role);
            return false;
        } else if (typeof allowedRole === 'string' && user.role !== allowedRole) {
            alert(`Access denied. This page is for ${allowedRole}s only.`);
            redirectToDashboard(user.role);
            return false;
        }
    }

    return true;
}