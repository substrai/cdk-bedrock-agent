"""Basic tests for BedrockAgentConstruct."""

import pytest


def test_import():
    """Test that the construct can be imported."""
    from substrai_cdk_bedrock_agent import BedrockAgentConstruct, BedrockAgentProps
    assert BedrockAgentConstruct is not None
    assert BedrockAgentProps is not None


def test_props_defaults():
    """Test that BedrockAgentProps has sensible defaults."""
    from substrai_cdk_bedrock_agent import BedrockAgentProps
    props = BedrockAgentProps(agent_name="test-agent")
    assert props.agent_name == "test-agent"
    assert props.model_id == "anthropic.claude-3-5-sonnet-20241022-v2:0"
    assert props.lambda_memory_mb == 512
    assert props.lambda_timeout_seconds == 300
    assert props.session_ttl_days == 7
    assert props.alarm_error_threshold == 5.0


def test_props_custom():
    """Test custom props."""
    from substrai_cdk_bedrock_agent import BedrockAgentProps
    props = BedrockAgentProps(
        agent_name="custom-agent",
        model_id="amazon.titan-text-express-v1",
        lambda_memory_mb=2048,
        session_ttl_days=30,
    )
    assert props.model_id == "amazon.titan-text-express-v1"
    assert props.lambda_memory_mb == 2048
    assert props.session_ttl_days == 30
