from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
import subprocess
import tempfile
import os
import shutil
import sys
from typing import Optional, Literal

app = FastAPI(title="Python/Java Code Executor API")

# Enable CORS for Flutter app
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, specify your Flutter app's domain
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class CodeExecutionRequest(BaseModel):
    language: Literal["python", "java"] = Field(default="python", description="Language to execute")
    code: str = Field(..., description="Source code to execute")
    timeout: Optional[int] = Field(default=5, description="Execution timeout in seconds", ge=1, le=30)

class CodeExecutionWithInputRequest(BaseModel):
    language: Literal["python", "java"] = Field(default="python", description="Language to execute")
    code: str = Field(..., description="Source code to execute")
    stdin_input: Optional[str] = Field(default="", description="Input to provide via stdin")
    timeout: Optional[int] = Field(default=5, description="Execution timeout in seconds", ge=1, le=30)

class CodeExecutionResponse(BaseModel):
    output: str
    error: str
    execution_time: float
    success: bool

@app.get("/")
async def root():
    return {
        "message": "Code Executor API",
        "version": "1.1",
        "languages": ["python", "java"],
        "endpoints": {
            "/execute": "POST - Execute code (no stdin)",
            "/execute-with-input": "POST - Execute code with stdin input",
            "/health": "GET - Health check"
        }
    }

@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "Code Executor"}

def run_code(language: str, code: str, stdin_input: str, timeout: int) -> CodeExecutionResponse:
    """
    Runs code for given language in a temp dir.
    For Java:
      - expects a public class Main with main(String[] args) and NO package line.
    """
    import time
    temp_dir = tempfile.mkdtemp()
    try:
        if language == "python":
            filename = os.path.join(temp_dir, "main.py")
            with open(filename, "w", encoding="utf-8") as f:
                f.write(code)

            start_time = time.time()
            process = subprocess.Popen(
                [sys.executable, filename],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.PIPE,
                text=True,
                cwd=temp_dir
            )
            try:
                stdout, stderr = process.communicate(input=stdin_input or "", timeout=timeout)
                exec_time = time.time() - start_time
                return CodeExecutionResponse(
                    output=stdout or "",
                    error=stderr or "",
                    execution_time=round(exec_time, 3),
                    success=process.returncode == 0
                )
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                exec_time = time.time() - start_time
                return CodeExecutionResponse(
                    output="",
                    error=f"Execution timed out after {timeout} seconds",
                    execution_time=round(exec_time, 3),
                    success=False
                )

        elif language == "java":
            # 1) Write Main.java
            java_file = os.path.join(temp_dir, "Main.java")
            with open(java_file, "w", encoding="utf-8") as f:
                f.write(code)

            # IMPORTANT: Expecting code like:
            # public class Main {
            #     public static void main(String[] args) { ... }
            # }
            # No "package" line. Class name must be Main.

            # 2) Compile
            import time
            compile_start = time.time()
            compile_proc = subprocess.Popen(
                ["javac", "Main.java"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=temp_dir
            )
            try:
                c_out, c_err = compile_proc.communicate(timeout=timeout)
                compile_time = time.time() - compile_start
            except subprocess.TimeoutExpired:
                compile_proc.kill()
                compile_proc.communicate()
                return CodeExecutionResponse(
                    output="",
                    error=f"Compilation timed out after {timeout} seconds",
                    execution_time=round(time.time() - compile_start, 3),
                    success=False
                )

            if compile_proc.returncode != 0:
                return CodeExecutionResponse(
                    output=c_out or "",
                    error=f"Compilation failed:\n{c_err}",
                    execution_time=round(compile_time, 3),
                    success=False
                )

            # 3) Run
            run_start = time.time()
            run_proc = subprocess.Popen(
                ["java", "-Xmx128m", "-Xms32m", "Main"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.PIPE,
                text=True,
                cwd=temp_dir
            )
            try:
                r_out, r_err = run_proc.communicate(input=stdin_input or "", timeout=timeout)
                run_time = time.time() - run_start
                total_time = compile_time + run_time
                return CodeExecutionResponse(
                    output=r_out or "",
                    error=r_err or "",
                    execution_time=round(total_time, 3),
                    success=run_proc.returncode == 0
                )
            except subprocess.TimeoutExpired:
                run_proc.kill()
                run_proc.communicate()
                total_time = compile_time + (time.time() - run_start)
                return CodeExecutionResponse(
                    output="",
                    error=f"Execution timed out after {timeout} seconds",
                    execution_time=round(total_time, 3),
                    success=False
                )
        else:
            return CodeExecutionResponse(
                output="",
                error=f"Unsupported language: {language}",
                execution_time=0.0,
                success=False
            )

    except Exception as e:
        return CodeExecutionResponse(
            output="",
            error=f"Server error: {str(e)}",
            execution_time=0.0,
            success=False
        )
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

@app.post("/execute", response_model=CodeExecutionResponse)
async def execute_code(request: CodeExecutionRequest):
    # No stdin in this endpoint
    return run_code(request.language, request.code, "", request.timeout)

@app.post("/execute-with-input", response_model=CodeExecutionResponse)
async def execute_code_with_input(request: CodeExecutionWithInputRequest):
    return run_code(request.language, request.code, request.stdin_input or "", request.timeout)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)