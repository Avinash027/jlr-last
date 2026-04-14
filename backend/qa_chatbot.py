import os
from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langchain_core.runnables import RunnablePassthrough
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_text_splitters import CharacterTextSplitter
from langchain_community.vectorstores import FAISS
from langchain_huggingface import HuggingFaceEmbeddings

# Load environment variables
load_dotenv()

class TranscriptQA:
    def __init__(self, transcript_path: str):
        """Initialize QA system with transcript file."""
        # Load transcript from file
        with open(transcript_path, 'r', encoding='utf-8') as f:
            self.transcript = f.read()
        
        # Get API key from environment
        groq_api_key = os.getenv("GROQ_API_KEY")
        if not groq_api_key:
            raise ValueError("GROQ_API_KEY not found in environment variables. Please check your .env file.")
        
        # Initialize Groq LLM
        self.llm = ChatGroq(
            groq_api_key=groq_api_key,
            model_name="llama-3.3-70b-versatile"
        )
        
        # Prepare vector store
        self._setup_vectorstore()
        
        print(f"✓ QA system initialized with transcript from: {transcript_path}")
        print(f"✓ Transcript length: {len(self.transcript)} characters\n")
    
    def _setup_vectorstore(self):
        """Set up vector store for RAG."""
        # Split transcript into chunks
        text_splitter = CharacterTextSplitter(
            separator="\n",
            chunk_size=1000,
            chunk_overlap=200,
            length_function=len
        )
        texts = text_splitter.split_text(self.transcript)
        
        # Create embeddings and vector store
        embeddings = HuggingFaceEmbeddings(model_name="sentence-transformers/all-MiniLM-L6-v2")
        self.vectorstore = FAISS.from_texts(texts, embeddings)
        
        # Create retriever
        self.retriever = self.vectorstore.as_retriever()
        
        # Create prompt template
        template = """Answer the question based only on the following context:
{context}

Question: {question}

Answer: """
        self.prompt = ChatPromptTemplate.from_template(template)
        
        # Create the RAG chain
        self.rag_chain = (
            {"context": self.retriever, "question": RunnablePassthrough()}
            | self.prompt
            | self.llm
            | StrOutputParser()
        )
    
    def ask(self, question: str) -> str:
        """Ask a question about the transcript."""
        try:
            answer = self.rag_chain.invoke(question)
            return answer
        except Exception as e:
            return f"Error: {str(e)}"
    
    def chat(self):
        """Start interactive chat session."""
        print("=" * 60)
        print("Interactive Q&A Chatbot")
        print("=" * 60)
        print("Ask questions about the transcript. Type 'quit' or 'exit' to end.\n")
        
        while True:
            question = input("You: ").strip()
            
            if question.lower() in ['quit', 'exit', 'q']:
                print("\nGoodbye!")
                break
            
            if not question:
                continue
            
            print("\nAssistant: ", end="")
            answer = self.ask(question)
            print(f"{answer}\n")

# Main execution
if __name__ == "__main__":
    import sys
    
    # Check if transcript file path is provided
    if len(sys.argv) < 2:
        print("Usage: python qa_chatbot.py <transcript_file_path>")
        print("\nExample: python qa_chatbot.py transcript.txt")
        sys.exit(1)
    
    transcript_file = sys.argv[1]
    
    # Check if file exists
    if not os.path.exists(transcript_file):
        print(f"Error: File '{transcript_file}' not found.")
        sys.exit(1)
    
    # Initialize and start chatbot
    try:
        qa_system = TranscriptQA(transcript_file)
        qa_system.chat()
    except Exception as e:
        print(f"Error initializing QA system: {str(e)}")
        sys.exit(1)

