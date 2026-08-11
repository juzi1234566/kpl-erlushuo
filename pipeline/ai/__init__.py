__all__ = ["MemeGenerator", "GenerationResult"]


def __getattr__(name: str):
    """延迟加载旧生梗模块，避免导入纯工具时被无关模型依赖阻塞。"""
    if name in __all__:
        from .meme_generator import GenerationResult, MemeGenerator

        return {"MemeGenerator": MemeGenerator, "GenerationResult": GenerationResult}[name]
    raise AttributeError(name)
