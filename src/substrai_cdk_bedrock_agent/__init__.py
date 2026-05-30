"""AWS CDK construct for deploying production-ready Bedrock AI agents."""

__version__ = "0.1.0"

from substrai_cdk_bedrock_agent.bedrock_agent_construct import (
    BedrockAgentConstruct,
    BedrockAgentProps,
)

__all__ = ["BedrockAgentConstruct", "BedrockAgentProps"]
