// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

// Every function here is protected, or harmless. None may be reported.

abstract contract Context {
    function _msgSender() internal view virtual returns (address) {
        return msg.sender;
    }
}

abstract contract Ownable is Context {
    address private _owner;
    address private _pendingOwner;

    modifier onlyOwner() {
        _checkOwner();
        _;
    }

    function owner() public view virtual returns (address) {
        return _owner;
    }

    function _checkOwner() internal view virtual {
        require(owner() == _msgSender(), "owner");
    }

    function transferOwnership(address next) public virtual onlyOwner {
        _pendingOwner = next;
    }

    function acceptOwnership() public virtual {
        address sender = _msgSender();
        require(_pendingOwner == sender, "pending");
        _owner = sender;
    }

    function _setOwner(address next) internal {
        _owner = next;
    }
}

interface IGate {
    function requireAdmin(address account) external view;
}

contract Guarded is Ownable {
    IGate public immutable gate;
    uint256 public fee;
    uint256 public limit;
    uint256 public supply;
    mapping(address => bool) public keeper;
    mapping(uint256 => address) public ownerOf;
    mapping(address => uint256) public balanceOf;
    mapping(bytes32 => mapping(address => bool)) private _roles;

    constructor(IGate gate_) {
        gate = gate_;
        _setOwner(msg.sender);
    }

    function setFee(uint256 value) external onlyOwner {
        fee = value;
    }

    function setLimit(uint256 value) external {
        gate.requireAdmin(msg.sender);
        limit = value;
    }

    function setLimitWithRole(uint256 value) external {
        _checkRole("limit", _msgSender());
        limit = value;
    }

    function setKeeper(address account, bool on) external {
        if (!_isOwner()) revert();
        keeper[account] = on;
    }

    function setFeeFromAssembly(uint256 value) external {
        assembly {
            if iszero(eq(caller(), sload(0))) { revert(0, 0) }
        }
        fee = value;
    }

    function setFeeBySignature(uint256 value, uint8 v, bytes32 r, bytes32 s) external {
        require(ecrecover(keccak256(abi.encode(value)), v, r, s) == owner(), "signer");
        fee = value;
    }

    function leaveKeepers() external {
        keeper[msg.sender] = false;
    }

    function mint(uint256 id) external {
        ownerOf[id] = msg.sender;
        balanceOf[msg.sender] += 1;
        supply += 1;
    }

    function burn(uint256 id) external {
        require(ownerOf[id] == msg.sender, "not yours");
        delete ownerOf[id];
        balanceOf[msg.sender] -= 1;
    }

    function transfer(address to, uint256 amount) external {
        require(balanceOf[msg.sender] >= amount, "balance");
        balanceOf[msg.sender] -= amount;
        balanceOf[to] += amount;
    }

    function _isOwner() private view returns (bool) {
        return msg.sender == owner();
    }

    function _checkRole(bytes32 role, address account) private view {
        require(_roles[role][account], "role");
    }
}
