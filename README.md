# AI IT Helpdesk Assistant 🤖
## Live Demo

[**AI-IT-Helpdesk – Open Live Website**](https://ai-it-helpdesk-gnry.onrender.com)

An AI-powered IT Helpdesk Assistant that helps employees resolve technical issues using Retrieval-Augmented Generation (RAG) and Agentic AI.

Employees can ask IT-related questions, receive AI-generated answers based on uploaded troubleshooting documents, and create support tickets when an issue needs further assistance.

## 📸 Project Demo

![AI IT Helpdesk Demo](screenshots/demo.png)

## 🚀 Key Features

- **AI-Powered Chatbot:** Answers employee IT-related queries.
- **RAG Integration:** Retrieves relevant information from uploaded PDF documents.
- **Agentic AI:** Uses tool calling to support actions such as ticket creation.
- **User Authentication:** Separate Admin and Employee roles.
- **Admin Dashboard:** Manage knowledge-base documents and support tickets.
- **Employee Dashboard:** Interact with the chatbot and access support features.
- **Chat History:** Stores user conversations.
- **Ticket Management:** Tracks employee support requests.

## 🛠️ Tech Stack

| Technology | Purpose |
|---|---|
| Python | Backend development |
| FastAPI | API and web application |
| HTML, CSS, JavaScript | Frontend |
| SQLite | Application database |
| ChromaDB | Vector database |
| Sentence Transformers | Text embeddings |
| PyPDFLoader | PDF document loading |
| Groq API | LLM responses |
| RAG | Context-based information retrieval |

## 🏗️ System Architecture

```text
             Employee / Admin
                    |
                    v
              Web Interface
                    |
                    v
               FastAPI
                    |
          Authentication & Roles
                    |
                    v
             AI Helpdesk Agent
                    |
             +------+------+
             |             |
             v             v
         RAG Pipeline   Agent Tools
             |             |
             v             v
          ChromaDB     Ticket System
             |
             v
        Relevant PDF Context
             |
             v
          Groq LLM
             |
             v
        AI Response
             |
             v
         Employee
```

## 📂 Project Structure

```text
AI-IT-Helpdesk/
│
├── data/
│   ├── pdfs/
│   └── vector_store/
│
├── screenshots/
│   └── dmo.png
│
├── static/
├── templates/
│
├── agent.py
├── auth.py
├── database.py
├── main.py
├── rag.py
│
├── PRD.md
├── README.md
├── requirements.txt
├── .env.example
└── .gitignore
```

## ⚙️ Installation & Setup

### 1. Clone the repository

```bash
git clone YOUR_GITHUB_REPOSITORY_URL
cd AI-IT-Helpdesk
```

### 2. Create a virtual environment

```bash
python -m venv venv
```

Activate it:

**Windows:**
```bash
venv\Scripts\activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment variables

Create a `.env` file using `.env.example` as a reference.

Add your required API credentials and application configuration.

**Never commit your actual `.env` file or API keys to GitHub.**

### 5. Run the application

```bash
uvicorn main:app --reload
```

Open:

```text
http://127.0.0.1:8000
```

*Note: The run command assumes the FastAPI application instance in main.py is named `app`.*

## 🗄️ Database

The application uses SQLite for application data and ChromaDB for vector-based document retrieval.

SQLite stores application records such as users, conversations and support tickets. ChromaDB stores document embeddings used by the RAG pipeline.

## ☁️ Deployment

Deployment configuration and public application URL will be added after successful cloud deployment.

## 🔐 Security

- API credentials are managed through environment variables.
- Passwords are stored as hashes.
- Sensitive files and local database files are excluded from Git tracking.

## 🎯 Project Objective

To build an intelligent IT support system that reduces repetitive troubleshooting work, provides context-aware answers, and helps employees raise support requests efficiently.

---

**Built with Python, FastAPI, RAG and Agentic AI.**