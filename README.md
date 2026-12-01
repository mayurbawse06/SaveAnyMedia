# SaveAnyMedia

A universal media processing platform built with Python and FastAPI.

## Project Overview

SaveAnyMedia aims to provide a simple interface for processing supported media links and accessing authorized media content.

## Technology Stack

- **Backend:** Python, FastAPI
- **Server:** Uvicorn
- **Frontend:** HTML, CSS, JavaScript
- **Version Control:** Git and GitHub
- **Media Processing:** FFmpeg (for permitted content)

## Current Features

- FastAPI application
- Home endpoint
- Health check endpoint
- Interactive API documentation

## Local Development

### 1. Clone the repository

```bash
git clone YOUR_GITHUB_REPOSITORY_URL
```

### 2. Create virtual environment

```bash
python -m venv venv
```

### 3. Activate environment (Windows PowerShell)

```powershell
.\venv\Scripts\Activate.ps1
```

### 4. Install dependencies

```bash
pip install -r requirements.txt
```

### 5. Start the server

```bash
python -m uvicorn app.main:app --reload
```

## API Documentation

Once the server is running:

- Home: http://127.0.0.1:8000/
- Health: http://127.0.0.1:8000/health
- Swagger UI: http://127.0.0.1:8000/docs

## Project Status

Currently in initial backend development.

## Responsible Use

The platform is intended for content users own or are authorized to access. Users must respect copyright laws and the terms of the relevant platforms.
