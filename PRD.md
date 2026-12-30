# PRODUCT REQUIREMENTS DOCUMENT (PRD)

# Project: Agentic AI IT Helpdesk Assistant

## 1. Project Overview

Build a simple AI-powered IT Helpdesk Assistant for company employees.

Employees can ask IT-related questions such as:

- Wi-Fi not connecting
- Laptop troubleshooting
- Email configuration
- VPN connection problems
- Software installation issues
- Printer problems

The system will retrieve relevant information from company IT documentation using my existing RAG pipeline and generate answers using Groq LLM.

If an employee cannot resolve an issue, the AI can offer to create an IT support ticket after employee confirmation.

The application should be simple, functional and suitable for demonstrating AI/GenAI engineering skills.

## 2. Existing RAG Pipeline – Most Important Requirement

I already have an existing RAG pipeline implemented in this notebook:

`Existing-RAG/1-RAG_pipeline (2).ipynb`

This notebook is the reference implementation.

The new application must reuse the existing RAG pipeline rather than creating a completely different RAG architecture.

### Existing pipeline stages

1. PDF Document Loading
2. Document Splitting
3. Embedding Generation
4. Vector Storage
5. Document Retrieval

### Existing technologies and components

- PyPDFLoader
- RecursiveCharacterTextSplitter
- SentenceTransformer
- all-MiniLM-L6-v2
- ChromaDB PersistentClient
- Existing collection: pdf_documents
- Existing retrieval implementation

### Implementation requirements

- Inspect the original notebook before writing code.
- Understand its classes, methods, functions and dependencies.
- Adapt its existing implementation into `rag.py`.
- Preserve its logical pipeline structure and retrieval approach.
- Keep the original notebook unchanged.
- Do not create an unrelated second RAG pipeline.
- Do not unnecessarily change the embedding model or vector database.
- Maintain compatibility with the existing ChromaDB collection and embedding dimensions.
- Fix genuine bugs if necessary and explain the changes.

The original notebook must remain in the `Existing-RAG` folder.

All new application files must be created inside `AI-IT-Helpdesk`.

## 3. Chunk Size and Configuration

My existing notebook uses:

- chunk_size = 500
- chunk_overlap = 50

These are initial values, not mandatory final values.

Evaluate whether they are suitable for IT troubleshooting documents.

Consider:
- Troubleshooting steps
- Numbered instructions
- Headings
- Error descriptions
- Configuration procedures

Choose a sensible chunk size and overlap based on document structure and retrieval quality.

Keep both settings configurable.

Do not change the complete RAG architecture just to optimize chunking.

Preserve page number and source filename metadata wherever possible.

## 4. Technology Stack

Use the following technologies:

| Component | Technology |
|---|---|
| Frontend | HTML, CSS, JavaScript |
| Backend | Python, FastAPI |
| Database | SQLite |
| LLM | Groq API |
| Embeddings | Sentence Transformers |
| Embedding Model | all-MiniLM-L6-v2 |
| Vector Database | ChromaDB |
| PDF Loading | PyPDFLoader |
| RAG | Existing notebook implementation |
| Agentic AI | Groq Tool Calling |

Do not introduce React, Next.js, PostgreSQL, Docker, LangGraph or unnecessary frameworks.

## 5. User Roles

### Employee

- Register and log in.
- Ask IT-related questions.
- Receive AI-generated answers.
- View personal chat history.
- View personal support tickets.
- Confirm or decline ticket creation.

### Admin

- Log in using an admin account.
- Upload IT troubleshooting PDFs.
- Add documents to the existing RAG knowledge base.
- View uploaded documents.
- View employee support tickets.
- Update ticket status.

Employees must not be allowed to upload knowledge-base PDFs.

## 6. Knowledge Base and PDF Upload

The application will contain IT-related documents such as:

1. Wi-Fi Troubleshooting Guide
2. Laptop Troubleshooting Guide
3. Email Configuration Guide
4. VPN Setup Guide
5. Software Installation Guide
6. Printer Troubleshooting Guide

Admin uploads the documents through the web application.

Save PDFs in:

`data/pdfs/`

After upload:

1. Load the PDF using the existing document loader.
2. Split it using the adapted existing chunking logic.
3. Generate embeddings using the existing embedding model.
4. Store the vectors in the existing compatible ChromaDB collection.
5. Preserve document metadata.
6. Avoid unnecessary duplicate ingestion.

## 7. RAG Chatbot Workflow

When an employee asks a question:

1. Receive the question from the frontend.
2. Generate the query embedding using the existing embedding approach.
3. Retrieve relevant document chunks from ChromaDB.
4. Pass the retrieved context and question to Groq.
5. Generate a clear answer grounded in the retrieved information.
6. Display the answer in the chat interface.
7. Save the conversation against the authenticated employee.

If the knowledge base does not contain sufficient information, the AI should clearly communicate this instead of inventing an answer.

## 8. Agentic AI and Tool Calling

Implement a simple agent workflow using Groq tool calling.

The agent should have three tools.

### Tool 1: search_knowledge_base

- Search the existing ChromaDB knowledge base.
- Retrieve relevant troubleshooting information.
- Return the retrieved context to the agent.

### Tool 2: create_support_ticket

- Create a support ticket in SQLite.
- Save authenticated employee ID.
- Save issue description.
- Initial status should be Open.
- Execute only after employee confirmation.

### Tool 3: get_my_tickets

- Retrieve tickets belonging to the authenticated employee only.

Do not create a complicated multi-agent system.

Do not use LangGraph.

## 9. Ticket Management

If the issue is unresolved, the AI should ask:

"I couldn't resolve this issue completely. Would you like me to create an IT support ticket?"

If the employee confirms:

- Create a ticket.
- Save the employee ID.
- Save issue description.
- Set status to Open.
- Display ticket ID and status.

If the employee declines, no ticket should be created.

Admin can update ticket status:

- Open
- In Progress
- Resolved

## 10. Database Design

Use SQLite.

### Table 1: users

| Column | Description |
|---|---|
| user_id | Primary key |
| name | Employee name |
| email | Unique email |
| password_hash | Secure hashed password |
| role | employee/admin |

### Table 2: tickets

| Column | Description |
|---|---|
| ticket_id | Primary key |
| user_id | Foreign key referencing users |
| issue | Issue description |
| status | Open / In Progress / Resolved |
| created_at | Creation timestamp |

### Table 3: chat_history

| Column | Description |
|---|---|
| chat_id | Primary key |
| user_id | Foreign key referencing users |
| message | Chat message |
| sender | user / assistant |
| created_at | Creation timestamp |

Employee data must be isolated using authenticated user identity.

## 11. Authentication and Security

- Implement employee registration and login.
- Hash passwords securely.
- Use secure session or token-based authentication.
- Protect backend routes.
- Implement employee/admin role authorization.
- Employees can only access their own chat history and tickets.
- Do not trust user IDs sent by frontend JavaScript.
- Keep Groq API key in `.env`.
- Never expose secrets in frontend code.
- Provide a safe way to configure the initial admin account.

## 12. Frontend Requirements

### Login Page

- Email
- Password
- Login button
- Registration link

### Registration Page

- Name
- Email
- Password
- Register button

### Employee Dashboard

- Chatbot interface
- Chat history
- My Tickets
- Logout

### Admin Dashboard

- PDF upload section
- Uploaded PDF list
- Support ticket list
- Ticket status update

Use a clean, modern, simple and responsive design.

Do not create unnecessary pages or complex animations.

## 13. Project Folder Structure

Create all application files inside `AI-IT-Helpdesk`.

```text
AI-IT-Helpdesk/
│
├── main.py
├── database.py
├── auth.py
├── rag.py
├── agent.py
├── requirements.txt
├── .env
├── .env.example
├── .gitignore
├── PRD.md
│
├── data/
│   ├── pdfs/
│   └── vector_store/
│
├── templates/
│   ├── login.html
│   ├── register.html
│   └── dashboard.html
│
└── static/
    ├── style.css
    └── script.js
```

The original RAG notebook must remain outside this application folder.

## 14. Application Architecture

```text
                 ADMIN
                   |
             Upload IT PDFs
                   |
           Existing RAG Pipeline
                   |
                ChromaDB
                   |
-----------------------------------------
                   |
                EMPLOYEE
                   |
              Login / Register
                   |
             Employee Dashboard
                   |
                AI Chatbot
                   |
              Agent Workflow
                   |
          Search Knowledge Base
                   |
              Existing RAG
                   |
              Retrieved Context
                   |
                 Groq
                   |
              AI Response
                   |
          Issue Unresolved?
                   |
             Ticket Confirmation
                   |
               SQLite
```

## 15. Out of Scope

Do not implement:

- Voice assistant
- WhatsApp integration
- Email notifications
- Multiple AI agents
- Docker or Kubernetes
- Cloud deployment
- Complex analytics
- Real company IT system integrations

## 16. Development Priority

Implement in this order:

1. Inspect the original RAG notebook.
2. Understand its actual pipeline.
3. Adapt the existing pipeline into rag.py.
4. Set up SQLite and authentication.
5. Implement admin PDF upload.
6. Integrate Groq.
7. Implement agent tool calling.
8. Build employee chatbot.
9. Implement ticket management.
10. Connect and test frontend and backend.

## 17. Final Acceptance Criteria

The MVP should allow:

1. Employee registration and login.
2. Admin login.
3. Admin PDF upload.
4. PDF ingestion through the adapted existing RAG pipeline.
5. Employee IT questions.
6. Context-based Groq answers.
7. Agent knowledge-base search.
8. Ticket creation after employee confirmation.
9. Personal employee chat history and tickets.
10. Admin ticket management.

The priority is a simple, functional and demonstrable MVP with readable code and no unnecessary complexity.