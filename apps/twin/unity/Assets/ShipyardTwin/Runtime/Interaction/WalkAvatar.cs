[assembly: System.Runtime.CompilerServices.InternalsVisibleTo("ShipyardTwin.Tests.PlayMode")]
[assembly: System.Runtime.CompilerServices.InternalsVisibleTo("ShipyardTwin.Tests.Editor")]

namespace ShipyardTwin
{
    /// <summary>
    /// Display preset of the third-person walk, chosen by anyone from the walk menu: 사원 (Worker), 관리자 (Steward),
    /// 임원 (Master). A Unity display setting only — it is not derived from, and does not grant, any ERP account or right.
    /// </summary>
    public enum WalkAvatar { Worker, Steward, Master }
}
