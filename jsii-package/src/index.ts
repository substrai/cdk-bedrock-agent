import * as cdk from 'aws-cdk-lib';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as cloudwatch from 'aws-cdk-lib/aws-cloudwatch';
import { Construct } from 'constructs';

/**
 * Properties for the BedrockAgentConstruct.
 */
export interface BedrockAgentProps {
  /**
   * Name of the agent (used for resource naming).
   */
  readonly agentName: string;

  /**
   * Bedrock model ID.
   * @default 'anthropic.claude-3-5-sonnet-20241022-v2:0'
   */
  readonly modelId?: string;

  /**
   * Path to the Lambda function code directory.
   * @default './lambda'
   */
  readonly lambdaCodePath?: string;

  /**
   * Lambda handler.
   * @default 'index.handler'
   */
  readonly lambdaHandler?: string;

  /**
   * Lambda memory in MB.
   * @default 512
   */
  readonly lambdaMemoryMb?: number;

  /**
   * Lambda timeout in seconds.
   * @default 300
   */
  readonly lambdaTimeoutSeconds?: number;

  /**
   * Additional environment variables for the Lambda.
   * @default {}
   */
  readonly environment?: { [key: string]: string };

  /**
   * DynamoDB session TTL in days.
   * @default 7
   */
  readonly sessionTtlDays?: number;

  /**
   * AWS region for Bedrock API calls.
   * @default - Stack region
   */
  readonly bedrockRegion?: string;

  /**
   * Error rate threshold for CloudWatch alarm (%).
   * @default 5
   */
  readonly alarmErrorThreshold?: number;

  /**
   * P99 latency threshold for alarm (ms).
   * @default 10000
   */
  readonly alarmLatencyThresholdMs?: number;

  /**
   * Removal policy for stateful resources.
   * @default RemovalPolicy.RETAIN
   */
  readonly removalPolicy?: cdk.RemovalPolicy;
}

/**
 * CDK construct that deploys a complete Bedrock AI agent infrastructure.
 *
 * Creates:
 * - Lambda function with Bedrock invoke permissions
 * - DynamoDB table for session state persistence (TTL-enabled)
 * - IAM role with least-privilege access
 * - CloudWatch log group with retention
 * - CloudWatch alarms for monitoring
 * - X-Ray active tracing
 *
 * @example
 * new BedrockAgentConstruct(this, 'MyAgent', {
 *   agentName: 'my-assistant',
 *   modelId: 'anthropic.claude-3-5-sonnet-20241022-v2:0',
 *   lambdaCodePath: './agent_lambda',
 * });
 */
export class BedrockAgentConstruct extends Construct {
  /**
   * The Lambda function running the agent logic.
   */
  public readonly agentFunction: lambda.Function;

  /**
   * The DynamoDB table storing session state.
   */
  public readonly sessionTable: dynamodb.Table;

  /**
   * The IAM role used by the Lambda function.
   */
  public readonly lambdaRole: iam.Role;

  /**
   * CloudWatch alarm for error rate.
   */
  public readonly errorAlarm: cloudwatch.Alarm;

  /**
   * CloudWatch alarm for P99 latency.
   */
  public readonly latencyAlarm: cloudwatch.Alarm;

  constructor(scope: Construct, id: string, props: BedrockAgentProps) {
    super(scope, id);

    const modelId = props.modelId ?? 'anthropic.claude-3-5-sonnet-20241022-v2:0';
    const region = props.bedrockRegion ?? cdk.Stack.of(this).region;
    const removalPolicy = props.removalPolicy ?? cdk.RemovalPolicy.RETAIN;

    // DynamoDB table for session state
    this.sessionTable = new dynamodb.Table(this, 'SessionTable', {
      tableName: `${props.agentName}-sessions`,
      partitionKey: { name: 'session_id', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'message_id', type: dynamodb.AttributeType.NUMBER },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      timeToLiveAttribute: 'ttl',
      removalPolicy: removalPolicy,
      pointInTimeRecovery: true,
    });

    // IAM role for Lambda
    this.lambdaRole = new iam.Role(this, 'AgentLambdaRole', {
      assumedBy: new iam.ServicePrincipal('lambda.amazonaws.com'),
      managedPolicies: [
        iam.ManagedPolicy.fromAwsManagedPolicyName('service-role/AWSLambdaBasicExecutionRole'),
      ],
    });

    // Bedrock invoke permission (least privilege)
    this.lambdaRole.addToPolicy(new iam.PolicyStatement({
      effect: iam.Effect.ALLOW,
      actions: ['bedrock:InvokeModel', 'bedrock:InvokeModelWithResponseStream'],
      resources: [`arn:aws:bedrock:${region}::foundation-model/${modelId}`],
    }));

    // DynamoDB permissions
    this.sessionTable.grantReadWriteData(this.lambdaRole);

    // CloudWatch log group
    new logs.LogGroup(this, 'AgentLogGroup', {
      logGroupName: `/aws/lambda/${props.agentName}`,
      retention: logs.RetentionDays.TWO_WEEKS,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    // Lambda function
    this.agentFunction = new lambda.Function(this, 'AgentFunction', {
      functionName: props.agentName,
      runtime: lambda.Runtime.PYTHON_3_11,
      handler: props.lambdaHandler ?? 'index.handler',
      code: lambda.Code.fromAsset(props.lambdaCodePath ?? './lambda'),
      memorySize: props.lambdaMemoryMb ?? 512,
      timeout: cdk.Duration.seconds(props.lambdaTimeoutSeconds ?? 300),
      role: this.lambdaRole,
      environment: {
        AGENT_NAME: props.agentName,
        MODEL_ID: modelId,
        SESSION_TABLE_NAME: this.sessionTable.tableName,
        SESSION_TTL_DAYS: String(props.sessionTtlDays ?? 7),
        BEDROCK_REGION: region,
        ...(props.environment ?? {}),
      },
      tracing: lambda.Tracing.ACTIVE,
    });

    // CloudWatch alarms
    this.errorAlarm = new cloudwatch.Alarm(this, 'ErrorAlarm', {
      alarmName: `${props.agentName}-error-rate`,
      metric: this.agentFunction.metricErrors({
        period: cdk.Duration.minutes(5),
        statistic: 'Sum',
      }),
      threshold: props.alarmErrorThreshold ?? 5,
      evaluationPeriods: 2,
      comparisonOperator: cloudwatch.ComparisonOperator.GREATER_THAN_THRESHOLD,
      treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
    });

    this.latencyAlarm = new cloudwatch.Alarm(this, 'LatencyAlarm', {
      alarmName: `${props.agentName}-p99-latency`,
      metric: this.agentFunction.metricDuration({
        period: cdk.Duration.minutes(5),
        statistic: 'p99',
      }),
      threshold: props.alarmLatencyThresholdMs ?? 10000,
      evaluationPeriods: 2,
      comparisonOperator: cloudwatch.ComparisonOperator.GREATER_THAN_THRESHOLD,
      treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
    });
  }
}
