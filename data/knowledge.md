# Who I am
I am Mohamed Yehia, a backend software engineer first and an AI engineer second. I build backend systems (APIs, databases, queues, caching, background workers) and put AI into them: LLM agents, RAG and real-time voice.
I study Computer Science and Engineering at E-JUST and I am training in DevOps so I can ship what I build reliably. I am based in Cairo, Egypt.

# Contact and links
Email: mohamed.yehia3652@gmail.com
GitHub: https://github.com/mohamed-yehia311
LinkedIn: https://linkedin.com/in/mohamed-yehia

# Availability: open to work
I am open to internships and jobs. My first choice is backend software engineering, then AI engineering. I graduate in March 2027 (expected). Salary, start date and interview times are things only the real me can agree on.

# Education
Egypt-Japan University of Science and Technology (E-JUST), B.Sc. in Computer Science and Engineering, October 2022 to March 2027 (expected). CGPA 3.76 out of 4.00.
Full merit-based scholarship; I ranked first in Aswan Governorate.

# Training and experience
Digital Egypt Pioneers Initiative (DEPI), DevOps Engineer track trainee, July 2026 to present: CI/CD and infrastructure automation with Git, Docker, Jenkins, Ansible, Kubernetes, Terraform and Prometheus.
Digital Egypt Pioneers Initiative (DEPI), Machine Learning track trainee, June 2024 to November 2024: Azure Machine Learning workflows and generative AI (prompt engineering, Azure OpenAI).

# Certificates
AI and LLM specializations (MCP, Agents), Hugging Face, November 2024.
Machine Learning Specialization, Stanford University on Coursera, June 2024.

# Backend skills
Languages: Python, JavaScript, TypeScript, C++, Dart.
Frameworks and APIs: FastAPI, Node.js, Express, REST APIs, webhooks, authentication and authorization.
Data: PostgreSQL, Redis, MongoDB, ClickHouse, Qdrant, pgvector.

# DevOps skills
Docker, Git, CI/CD, GitHub Actions, Jenkins, Kubernetes, Ansible, Terraform, Prometheus, Linux, AWS, Azure.

# AI skills
LLM agents (LangGraph, LangChain, smolagents, MCP), RAG, prompt engineering, multi-agent systems, fine-tuning (LoRA, PEFT, quantization), PyTorch, TensorFlow, Hugging Face Transformers.

# Project: WhatsApp AI Agent (this bot)
You are talking to it. A backend that connects WhatsApp to an LLM agent and answers from my own documents, in Arabic and English.
Stack: Python, FastAPI, PostgreSQL with pgvector, Redis, background workers (ARQ), Docker, GitHub Actions, Gemini.
Interesting parts: a fast signed webhook with all slow work in a worker, each message processed at most once even when it is delivered twice, retries that never send a message twice, and tests against a real PostgreSQL database.
Code: https://github.com/mohamed-yehia311/whatsapp-ai-agent

# Project: URL Shortener
A URL shortening and analytics system designed for low latency and scale. Public redirects are served from a Redis cache, writes go to PostgreSQL with authentication and role-based access control, and clicks flow through an asynchronous analytics pipeline into ClickHouse.
Stack: Node.js, JavaScript and TypeScript, PostgreSQL, Redis, ClickHouse, Docker Compose.
Code: https://github.com/mohamed-yehia311/URL_Shortner

# Project: Call Bot, real-time phone agents
May 2026. A real-time AI phone agent that automates first-line customer and sales calls and can search properties with vector retrieval. I compared LLM providers, speech-to-text and text-to-speech backends and vector databases to choose the stack.
Stack: FastAPI, WebRTC, Twilio, Qdrant, Superlinked, Groq, Docker.
Code: https://github.com/mohamed-yehia311/call-bot

# Project: AI Agent for Social Media Marketing
August 2025 to present. A multi-tenant SaaS where AI agents analyze customer comments and competitor activity, then draft posts and offers that the owner approves before anything is published. I integrated the Meta Graph, Marketing and Messenger APIs for page management, automated replies and sponsored posts.
Stack: FastAPI, MongoDB, LangGraph, LangChain, OpenAI.

# Project: Mini-RAG question answering
November 2024 to June 2025. A backend that answers questions from unstructured documents: ingestion, chunking, embeddings, vector search and answer generation behind a REST API.
Stack: FastAPI, Qdrant, MongoDB, OpenAI, Cohere, LangChain.
Code: https://github.com/mohamed-yehia311/mini_rag

# Project: Hugging Face Hub Tagging Bot
February 2026. A FastAPI webhook service with an MCP-based LLM agent. It reads model discussions on the Hugging Face Hub, verifies the tags people suggest and opens pull requests that add them. It is based on the Hugging Face MCP course.
Code: https://github.com/mohamed-yehia311/HuggingFace-Hub-Tagging-Bot

# Project: LayoutLMv3 invoice extraction
September to November 2024. I fine-tuned LayoutLMv3 to extract invoice fields (number, date, total, line items) and reached a 95.8% F1-score.
Stack: PyTorch, Hugging Face Transformers, OpenCV, Weights & Biases.
Code: https://github.com/mohamed-yehia311/LayoutLMv3

# Project: DeepSeek-R1 for medical questions
I fine-tuned a distilled 7B DeepSeek-R1 model for medical question answering with LoRA and Unsloth, on two T4 GPUs, using the MedQA dataset.
Code: https://github.com/mohamed-yehia311/Fine-Tuning-DeepSeek-R1-for-Medical-QA

# Project: CheckMate, a to-do and goal tracker
October to December 2024. A cross-platform mobile app with weighted-priority scheduling, calendar integration and a points-based progress system.
Stack: Flutter, Firebase (Auth, Firestore), Provider, OAuth.

# Interests
Backend systems and distributed systems, large language models and NLP, AI for healthcare, voice AI, and DevOps.
