from datetime import datetime
from typing import List, Optional
from sqlalchemy import create_engine, Column, Integer, String, DateTime, ForeignKey, Text, JSON, Float
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship

from .config import DATABASE_URL

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

RISK_SCORES = {"low": 1, "medium": 2, "high": 3, "critical": 4}


def risk_to_score(level: str) -> int:
    return RISK_SCORES.get(level, 0)


class AnalysisResult(Base):
    __tablename__ = "analysis_results"

    id = Column(Integer, primary_key=True, index=True)
    repo_path = Column(String, index=True)
    commit_hash = Column(String, index=True)
    branch = Column(String, nullable=True)
    author = Column(String, nullable=True)
    message = Column(Text, nullable=True)
    risk_level = Column(String, index=True)
    risk_score = Column(Integer, default=0)
    summary = Column(Text)
    previous_analysis_id = Column(Integer, ForeignKey("analysis_results.id"), nullable=True)
    chain_merged = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

    changed_files = relationship("ChangedFile", back_populates="analysis", cascade="all, delete-orphan")
    impacted_modules = relationship("ImpactedModule", back_populates="analysis", cascade="all, delete-orphan")


class ChangedFile(Base):
    __tablename__ = "changed_files"

    id = Column(Integer, primary_key=True, index=True)
    analysis_id = Column(Integer, ForeignKey("analysis_results.id"))
    file_path = Column(String)
    language = Column(String)
    diff = Column(Text)
    changed_functions = Column(JSON)

    analysis = relationship("AnalysisResult", back_populates="changed_files")


class ImpactedModule(Base):
    __tablename__ = "impacted_modules"

    id = Column(Integer, primary_key=True, index=True)
    analysis_id = Column(Integer, ForeignKey("analysis_results.id"))
    file_path = Column(String)
    risk_level = Column(String)
    reason = Column(Text)
    impacted_functions = Column(JSON)

    analysis = relationship("AnalysisResult", back_populates="impacted_modules")


class CallGraph(Base):
    __tablename__ = "call_graphs"

    id = Column(Integer, primary_key=True, index=True)
    repo_path = Column(String, index=True)
    file_path = Column(String)
    function_name = Column(String)
    calls = Column(JSON)
    called_by = Column(JSON)
    last_updated = Column(DateTime, default=datetime.utcnow)


def init_db():
    Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
