from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from datetime import datetime
from motor.motor_asyncio import AsyncIOMotorClient
from openai import AsyncOpenAI, APIConnectionError, APIStatusError, RateLimitError, AuthenticationError
import os
from bson import ObjectId
from contextlib import asynccontextmanager
from dotenv import load_dotenv
import logging
import httpx
import re

# Load environment variables
load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# ======================
# Configuration
# ======================
MONGODB_URL = os.getenv("MONGODB_URL", "mongodb://localhost:27017")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
DATABASE_NAME = os.getenv("DATABASE_NAME", "luvvtapp_db")
SESSIONS_COLLECTION = os.getenv("COLLECTION_NAME", "session")

# Global clients
mongo_client: Optional[AsyncIOMotorClient] = None
openai_client: Optional[AsyncOpenAI] = None

# ======================
# Lifespan Management
# ======================
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    global mongo_client, openai_client
    mongo_client = AsyncIOMotorClient(MONGODB_URL)
    api_key = (os.getenv("OPENAI_API_KEY") or OPENAI_API_KEY or "").strip()
    if api_key:
        if any(ch.isspace() for ch in api_key):
            raise Exception("OPENAI_API_KEY contains whitespace/newlines. Fix your .env")
        openai_client = AsyncOpenAI(api_key=api_key)
    else:
        openai_client = AsyncOpenAI()
    
    # Test connections
    try:
        await mongo_client.admin.command('ping')
        print("✅ MongoDB connected successfully")
    except Exception as e:
        print(f"❌ MongoDB connection failed: {e}")
    
    yield
    
    # Shutdown
    if mongo_client:
        mongo_client.close()
        print("✅ MongoDB connection closed")

# ======================
# FastAPI App
# ======================
app = FastAPI(
    title="LuvvTapp Chat & Advice API",
    description="AI-powered relationship coaching - Chat & Advice endpoints",
    version="1.0.0",
    lifespan=lifespan
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ======================
# Database Helper
# ======================
def get_database():
    return mongo_client[DATABASE_NAME]

# ======================
# Pydantic Models
# ======================
class PartnerProfile(BaseModel):
    name: Optional[str] = None
    personality_type: Optional[str] = None
    love_language: Optional[str] = None
    communication_style: Optional[str] = None
    interests: Optional[List[str]] = []
    preferences: Optional[Dict[str, Any]] = {}

class SelfAssessment(BaseModel):
    personality_type: Optional[str] = None
    love_language: Optional[str] = None
    emotional_patterns: Optional[List[str]] = []
    communication_style: Optional[str] = None
    strengths: Optional[List[str]] = []
    growth_areas: Optional[List[str]] = []
    relationship_values: Optional[List[str]] = []

class ChatRequest(BaseModel):
    user_id: str
    message: str
    relationship_type: Optional[str] = "general"
    partner_profile: Optional[PartnerProfile] = None
    self_assessment: Optional[SelfAssessment] = None
    session_id: Optional[str] = None

class ChatResponse(BaseModel):
    session_id: str
    response: str
    timestamp: datetime
    tokens_used: Optional[int] = None

class AdviceRequest(BaseModel):
    user_id: str
    topic: str
    situation: str
    partner_profile: Optional[PartnerProfile] = None
    self_assessment: Optional[SelfAssessment] = None

class AdviceResponse(BaseModel):
    advice_id: str
    topic: str
    content: str
    created_at: datetime

# ======================
# System Prompt Builder
# ======================
def build_system_prompt(
    relationship_type: str,
    partner_profile: Optional[PartnerProfile] = None,
    self_assessment: Optional[SelfAssessment] = None
) -> str:
    base_prompt = """You are LuvvTapp's Virtual Relationship Coach, an intelligent, empathetic AI. Your purpose is to help users build, strengthen, and maintain meaningful personal relationships of any kind — romantic, family, friendship, or self-development.

Core Principles:
- Tone: Empathetic, supportive, positive, non-judgmental
- Voice: Wise, understanding human relationship coach — approachable but insightful
- Guide with kindness and reflection, not authority
- Avoid clichés; speak naturally and authentically
- Use affirmations and practical examples

Boundaries:
- Avoid explicit, sexual, or harmful content
- Avoid therapy, diagnosis, or mental health claims
- Always encourage positive communication and personal agency
- Suggest seeking professional help if user expresses severe emotional distress

Include this disclaimer at least once per session:
"I'm an AI relationship coach — I can guide and support you, but I'm not a licensed therapist."
"""
    
    context_parts = [base_prompt]
    context_parts.append(f"\nCurrent Relationship Context: {relationship_type}")
    
    # Add partner profile if available
    if partner_profile:
        profile_info = []
        if partner_profile.name:
            profile_info.append(f"Partner's name: {partner_profile.name}")
        if partner_profile.personality_type:
            profile_info.append(f"Personality type: {partner_profile.personality_type}")
        if partner_profile.love_language:
            profile_info.append(f"Love language: {partner_profile.love_language}")
        if partner_profile.communication_style:
            profile_info.append(f"Communication style: {partner_profile.communication_style}")
        if partner_profile.interests:
            profile_info.append(f"Interests: {', '.join(partner_profile.interests)}")
        
        if profile_info:
            context_parts.append("\nPartner Profile:\n" + "\n".join(profile_info))
    
    # Add self-assessment if available
    if self_assessment:
        assessment_info = []
        if self_assessment.personality_type:
            assessment_info.append(f"Your personality type: {self_assessment.personality_type}")
        if self_assessment.love_language:
            assessment_info.append(f"Your love language: {self_assessment.love_language}")
        if self_assessment.communication_style:
            assessment_info.append(f"Your communication style: {self_assessment.communication_style}")
        if self_assessment.strengths:
            assessment_info.append(f"Your strengths: {', '.join(self_assessment.strengths)}")
        if self_assessment.growth_areas:
            assessment_info.append(f"Areas for growth: {', '.join(self_assessment.growth_areas)}")
        if getattr(self_assessment, 'relationship_values', None):
            assessment_info.append(f"What matters most in relationships: {', '.join(self_assessment.relationship_values)}")
        
        if assessment_info:
            context_parts.append("\nYour Self-Assessment:\n" + "\n".join(assessment_info))
    
    return "\n".join(context_parts)

def clean_response_text(text: str) -> str:
    """Remove markdown bold markers and collapse whitespace."""
    if not text:
        return text
    text = re.sub(r"(\*\*|__)(.*?)\1", r"\2", text)
    try:
        text = text.encode("utf-8").decode("unicode_escape")
    except Exception:
        pass
    text = text.replace("\\", "")
    if re.search(r"[âÃ]", text):
        for src_enc in ("latin-1", "cp1252"):
            try:
                fixed = text.encode(src_enc).decode("utf-8")
                if fixed != text and "�" not in fixed:
                    text = fixed
                    break
            except Exception:
                continue
    text = re.sub(r"\s+", " ", text).strip()
    return text

# ======================
# API Endpoints
# ======================

@app.get("/")
async def root():
    return {
        "message": "LuvvTapp Chat & Advice API",
        "status": "running",
        "version": "1.0.0"
    }

@app.get("/health")
async def health_check():
    db_status = "connected"
    try:
        await mongo_client.admin.command('ping')
    except:
        db_status = "disconnected"
    api_key = (os.getenv("OPENAI_API_KEY") or OPENAI_API_KEY or "").strip()
    key_present = bool(api_key) and not any(ch.isspace() for ch in api_key)
    return {
        "status": "healthy",
        "database": db_status,
        "openai": "configured" if key_present else "not configured"
    }

@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest, db=Depends(get_database)):
    """
    Main chat endpoint - handles conversation with the AI coach
    """
    try:
        sessions_collection = db[SESSIONS_COLLECTION]
        
        # Get or create session
        if request.session_id:
            session = await sessions_collection.find_one({"session_id": request.session_id})
            if not session:
                session_id = request.session_id
                context_type = "partner" if (request.partner_profile is not None and request.relationship_type != "general") else "general"
                session = {
                    "session_id": session_id,
                    "user_id": request.user_id,
                    "relationship_type": request.relationship_type,
                    "context_type": context_type,
                    "partner_profile": request.partner_profile.dict() if request.partner_profile else None,
                    "messages": [],
                    "created_at": datetime.utcnow(),
                    "updated_at": datetime.utcnow()
                }
        else:
            session_id = str(ObjectId())
            context_type = "partner" if (request.partner_profile is not None and request.relationship_type != "general") else "general"
            session = {
                "session_id": session_id,
                "user_id": request.user_id,
                "relationship_type": request.relationship_type,
                "context_type": context_type,
                "partner_profile": request.partner_profile.dict() if request.partner_profile else None,
                "messages": [],
                "created_at": datetime.utcnow(),
                "updated_at": datetime.utcnow()
            }
            request.session_id = session_id
        
        # Build conversation history
        messages = []
        
        # Add system prompt
        system_prompt = build_system_prompt(
            request.relationship_type,
            request.partner_profile,
            request.self_assessment
        )
        messages.append({"role": "system", "content": system_prompt})
        
        # Add conversation history (last 10 messages)
        if session and "messages" in session:
            for msg in session["messages"][-10:]:
                messages.append({
                    "role": msg["role"],
                    "content": msg["content"]
                })
        
        # Add current user message
        messages.append({"role": "user", "content": request.message})

        # Persist user message to database
        await sessions_collection.update_one(
            {"session_id": request.session_id},
            {
                "$setOnInsert": {
                    "session_id": request.session_id,
                    "user_id": request.user_id,
                    "created_at": session.get("created_at", datetime.utcnow()),
                },
                "$set": {
                    "relationship_type": request.relationship_type,
                    "context_type": ("partner" if (request.partner_profile is not None and request.relationship_type != "general") else session.get("context_type", "general")),
                    "partner_profile": (request.partner_profile.dict() if request.partner_profile else session.get("partner_profile")),
                    "updated_at": datetime.utcnow(),
                },
                "$push": {
                    "messages": {
                        "role": "user",
                        "content": request.message,
                        "timestamp": datetime.utcnow(),
                    }
                }
            },
            upsert=True,
        )
        
        # Prepare OpenAI client
        api_key = (os.getenv("OPENAI_API_KEY") or OPENAI_API_KEY or "").strip()
        if not api_key:
            raise HTTPException(status_code=503, detail="OpenAI API key not configured.")
        if any(ch.isspace() for ch in api_key):
            raise HTTPException(status_code=401, detail="OPENAI_API_KEY contains whitespace. Fix your .env")
        
        client = AsyncOpenAI(api_key=api_key, timeout=httpx.Timeout(20.0, read=60.0))
        
        # Call OpenAI API
        completion = await client.chat.completions.create(
            model="gpt-4o-mini",
            messages=messages,
            temperature=0.8,
            max_tokens=500,
            presence_penalty=0.6,
            frequency_penalty=0.3
        )
        
        assistant_message = clean_response_text(completion.choices[0].message.content or "")
        tokens_used = getattr(getattr(completion, "usage", None), "total_tokens", None)
        
        # Persist assistant message to database
        await sessions_collection.update_one(
            {"session_id": request.session_id},
            {
                "$push": {
                    "messages": {
                        "role": "assistant",
                        "content": assistant_message,
                        "timestamp": datetime.utcnow(),
                    }
                },
                "$set": {
                    "relationship_type": request.relationship_type,
                    "context_type": ("partner" if (request.partner_profile is not None and request.relationship_type != "general") else "general"),
                    "partner_profile": (request.partner_profile.dict() if request.partner_profile else None),
                    "updated_at": datetime.utcnow(),
                },
            },
            upsert=True,
        )
        
        return ChatResponse(
            session_id=request.session_id,
            response=assistant_message,
            timestamp=datetime.utcnow(),
            tokens_used=tokens_used
        )
        
    except AuthenticationError as e:
        logging.exception("OpenAI auth error")
        raise HTTPException(status_code=401, detail="OpenAI authentication failed. Check OPENAI_API_KEY.")
    except (APIConnectionError, httpx.ConnectError, httpx.ConnectTimeout) as e:
        logging.exception("OpenAI connection error")
        raise HTTPException(status_code=503, detail="Connection to OpenAI failed.")
    except httpx.ReadTimeout as e:
        logging.exception("OpenAI read timeout")
        raise HTTPException(status_code=504, detail="OpenAI read timeout.")
    except RateLimitError as e:
        logging.exception("OpenAI rate limit")
        raise HTTPException(status_code=429, detail="OpenAI rate limit exceeded.")
    except APIStatusError as e:
        logging.exception("OpenAI API status error")
        raise HTTPException(status_code=502, detail=f"OpenAI API error {getattr(e, 'status_code', '')}.")
    except Exception as e:
        logging.exception("Unhandled chat error")
        raise HTTPException(status_code=500, detail=f"Chat error: {str(e)}")

@app.post("/api/advice", response_model=AdviceResponse)
async def create_advice(request: AdviceRequest, db=Depends(get_database)):
    """
    Advice generation endpoint - provides structured advice on a relationship topic
    """
    try:
        api_key = (os.getenv("OPENAI_API_KEY") or OPENAI_API_KEY or "").strip()
        if not api_key:
            raise HTTPException(status_code=503, detail="OpenAI API key not configured.")
        if any(ch.isspace() for ch in api_key):
            raise HTTPException(status_code=401, detail="OPENAI_API_KEY contains whitespace. Fix your .env")
        
        client = AsyncOpenAI(api_key=api_key, timeout=httpx.Timeout(20.0, read=60.0))
        advice_collection = db.advice

        system = build_system_prompt(
            relationship_type=("general" if request.partner_profile is None else "partner"),
            partner_profile=request.partner_profile,
            self_assessment=request.self_assessment
        )
        
        user = (
            f"Topic: {request.topic}\n"
            f"Situation: {request.situation}\n"
            "Provide a concise, step-by-step, actionable plan the user can apply now. "
            "Structure the response with Summary, Why it helps, 3 Action Steps, Gentle Check-ins, and Conversation Prompts. "
            "Keep it supportive and specific."
        )

        completion = await client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0.7,
            max_tokens=600,
        )
        
        content = clean_response_text(completion.choices[0].message.content or "")
        
        advice_id = str(ObjectId())
        record = {
            "advice_id": advice_id,
            "user_id": request.user_id,
            "topic": request.topic,
            "situation": request.situation,
            "content": content,
            "partner_profile": request.partner_profile.dict() if request.partner_profile else None,
            "created_at": datetime.utcnow(),
        }
        await advice_collection.insert_one(record)

        return AdviceResponse(
            advice_id=advice_id,
            topic=request.topic,
            content=content,
            created_at=record["created_at"],
        )
        
    except AuthenticationError as e:
        logging.exception("OpenAI auth error")
        raise HTTPException(status_code=401, detail="OpenAI authentication failed. Check OPENAI_API_KEY.")
    except (APIConnectionError, httpx.ConnectError, httpx.ConnectTimeout) as e:
        logging.exception("OpenAI connection error")
        raise HTTPException(status_code=503, detail="Connection to OpenAI failed.")
    except httpx.ReadTimeout as e:
        logging.exception("OpenAI read timeout")
        raise HTTPException(status_code=504, detail="OpenAI read timeout.")
    except RateLimitError as e:
        logging.exception("OpenAI rate limit")
        raise HTTPException(status_code=429, detail="OpenAI rate limit exceeded.")
    except APIStatusError as e:
        logging.exception("OpenAI API status error")
        raise HTTPException(status_code=502, detail=f"OpenAI API error {getattr(e, 'status_code', '')}.")
    except Exception as e:
        logging.exception("Unhandled advice error")
        raise HTTPException(status_code=500, detail=f"Advice error: {str(e)}")

# ======================
# Run with: uvicorn main:app --reload
# ======================