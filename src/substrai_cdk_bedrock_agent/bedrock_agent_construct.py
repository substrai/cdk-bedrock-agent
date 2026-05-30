"""CDK construct for deploying a production-ready Bedrock AI agent.

Provisions:
- Lambda function for agent logic
- DynamoDB table for session state (TTL-enabled)
- IAM roles with least-privilege Bedrock permissions
- CloudWatch alarms for error rate and latency
- Optional OpenSearch Serverless collection for RAG
"""

from dataclasses import dataclass, field
from typing import Optional, Sequence

from aws_cdk import (
    Duration,
    RemovalPolicy,
    Stack,
    aws_cloudwatch as cloudwatch,
    aws_cloudwatch_actions as cw_actions,
    aws_dynamodb as dynamodb,
    aws_iam as iam,
    aws_lambda as lambda_,
    aws_logs as logs,
)
from constructs import Construct


@dataclass
class BedrockAgentProps:
    """Configuration properties for the Bedrock Agent construct.

    Attributes:
        agent_name: Name of the agent (used for resource naming).
        model_id: Bedrock model ID (e.g., 'anthropic.claude-3-5-sonnet-20241022-v2:0').
        lambda_code_path: Path to the Lambda function code directory.
        lambda_handler: Lambda handler (e.g., 'index.handler').
        lambda_runtime: Lambda runtime. Defaults to Python 3.12.
        lambda_memory_mb: Lambda memory in MB. Defaults to 512.
        lambda_timeout_seconds: Lambda timeout in seconds. Defaults to 300.
        environment: Additional environment variables for the Lambda.
        session_ttl_days: DynamoDB session TTL in days. Defaults to 7.
        enable_opensearch: Whether to create OpenSearch resources for RAG.
        bedrock_region: AWS region for Bedrock API calls. Defaults to stack region.
        alarm_error_threshold: Error rate threshold for CloudWatch alarm (%). Defaults to 5.
        alarm_latency_threshold_ms: P99 latency threshold for alarm (ms). Defaults to 10000.
        removal_policy: Removal policy for stateful resources. Defaults to RETAIN.
    """

    agent_name: str
    model_id: str = "anthropic.claude-3-5-sonnet-20241022-v2:0"
    lambda_code_path: str = "./lambda"
    lambda_handler: str = "index.handler"
    lambda_runtime: lambda_.Runtime = lambda_.Runtime.PYTHON_3_12
    lambda_memory_mb: int = 512
    lambda_timeout_seconds: int = 300
    environment: dict = field(default_factory=dict)
    session_ttl_days: int = 7
    enable_opensearch: bool = False
    bedrock_region: Optional[str] = None
    alarm_error_threshold: float = 5.0
    alarm_latency_threshold_ms: int = 10000
    removal_policy: RemovalPolicy = RemovalPolicy.RETAIN


class BedrockAgentConstruct(Construct):
    """CDK construct that deploys a complete Bedrock AI agent infrastructure.

    Creates:
    - Lambda function with Bedrock invoke permissions
    - DynamoDB table for session state persistence
    - IAM role with least-privilege access
    - CloudWatch log group with retention
    - CloudWatch alarms for monitoring

    Usage:
        from substrai_cdk_bedrock_agent import BedrockAgentConstruct, BedrockAgentProps

        agent = BedrockAgentConstruct(self, "MyAgent", props=BedrockAgentProps(
            agent_name="my-assistant",
            model_id="anthropic.claude-3-5-sonnet-20241022-v2:0",
            lambda_code_path="./agent_lambda",
        ))
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        props: BedrockAgentProps,
    ) -> None:
        super().__init__(scope, construct_id)

        self._props = props
        region = props.bedrock_region or Stack.of(self).region

        # DynamoDB table for session state
        self.session_table = dynamodb.Table(
            self,
            "SessionTable",
            table_name=f"{props.agent_name}-sessions",
            partition_key=dynamodb.Attribute(
                name="session_id", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="message_id", type=dynamodb.AttributeType.NUMBER
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="ttl",
            removal_policy=props.removal_policy,
            point_in_time_recovery=True,
        )

        # IAM role for Lambda
        self.lambda_role = iam.Role(
            self,
            "AgentLambdaRole",
            assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
            managed_policies=[
                iam.ManagedPolicy.from_aws_managed_policy_name(
                    "service-role/AWSLambdaBasicExecutionRole"
                ),
            ],
        )

        # Bedrock invoke permission (least privilege)
        self.lambda_role.add_to_policy(
            iam.PolicyStatement(
                effect=iam.Effect.ALLOW,
                actions=["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
                resources=[
                    f"arn:aws:bedrock:{region}::foundation-model/{props.model_id}",
                ],
            )
        )

        # DynamoDB permissions
        self.session_table.grant_read_write_data(self.lambda_role)

        # CloudWatch log group
        self.log_group = logs.LogGroup(
            self,
            "AgentLogGroup",
            log_group_name=f"/aws/lambda/{props.agent_name}",
            retention=logs.RetentionDays.TWO_WEEKS,
            removal_policy=RemovalPolicy.DESTROY,
        )

        # Lambda function
        environment = {
            "AGENT_NAME": props.agent_name,
            "MODEL_ID": props.model_id,
            "SESSION_TABLE_NAME": self.session_table.table_name,
            "SESSION_TTL_DAYS": str(props.session_ttl_days),
            "BEDROCK_REGION": region,
            **props.environment,
        }

        self.agent_function = lambda_.Function(
            self,
            "AgentFunction",
            function_name=props.agent_name,
            runtime=props.lambda_runtime,
            handler=props.lambda_handler,
            code=lambda_.Code.from_asset(props.lambda_code_path),
            memory_size=props.lambda_memory_mb,
            timeout=Duration.seconds(props.lambda_timeout_seconds),
            role=self.lambda_role,
            environment=environment,
            log_group=self.log_group,
            tracing=lambda_.Tracing.ACTIVE,
        )

        # CloudWatch alarms
        self.error_alarm = cloudwatch.Alarm(
            self,
            "ErrorAlarm",
            alarm_name=f"{props.agent_name}-error-rate",
            metric=self.agent_function.metric_errors(
                period=Duration.minutes(5),
                statistic="Sum",
            ),
            threshold=props.alarm_error_threshold,
            evaluation_periods=2,
            comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_THRESHOLD,
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )

        self.latency_alarm = cloudwatch.Alarm(
            self,
            "LatencyAlarm",
            alarm_name=f"{props.agent_name}-p99-latency",
            metric=self.agent_function.metric_duration(
                period=Duration.minutes(5),
                statistic="p99",
            ),
            threshold=props.alarm_latency_threshold_ms,
            evaluation_periods=2,
            comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_THRESHOLD,
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )
